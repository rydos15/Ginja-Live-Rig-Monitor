"""Native Windows Core Audio endpoint integration (no pycaw dependency).

COM pointers are acquired and released on the same worker thread. The default
console/multimedia/communications roles are tried in that order of preference;
if there is no default, only an unambiguous single active device is considered.
"""
import ctypes as C
import sys
import uuid
from dataclasses import dataclass

I32=C.c_int32
U32=C.c_uint32
FLOAT=C.c_float
PTR=C.c_void_p
HR=I32

class GUID(C.Structure):
    _fields_=[('Data1',U32),('Data2',C.c_uint16),('Data3',C.c_uint16),('Data4',C.c_ubyte*8)]
    @classmethod
    def parse(cls,s):return cls.from_buffer_copy(uuid.UUID(s).bytes_le)

class PROPERTYKEY(C.Structure):
    _fields_=[('fmtid',GUID),('pid',U32)]

class PROPUNION(C.Union):
    # PROPVARIANT contains a counted-array variant: pointer plus count, which
    # makes its data union 16 bytes on 64-bit Windows and 8 on 32-bit Windows.
    _fields_=[('pwszVal',PTR),('blob',C.c_ubyte*(16 if C.sizeof(PTR)==8 else 8)),('align',C.c_int64)]

class PROPVARIANT(C.Structure):
    _fields_=[('vt',C.c_uint16),('reserved1',C.c_uint16),('reserved2',C.c_uint16),('reserved3',C.c_uint16),('value',PROPUNION)]

CLS_MM=GUID.parse('BCDE0395-E52F-467C-8E3D-C4579291692E')
IID_ENUM=GUID.parse('A95664D2-9614-4F35-A746-DE8DB63617E6')
IID_VOLUME=GUID.parse('5CDF2C82-841E-4546-9722-0CF74078229A')
PKEY_NAME=PROPERTYKEY(GUID.parse('A45C254E-DF1C-4EFD-8020-67D146A850E0'),14)
CLSCTX_ALL=23
ROLE_NAMES={0:'console default',1:'multimedia default',2:'communications default'}

@dataclass(frozen=True)
class NativeEndpoint:
    level:int|None=None
    mute:bool|None=None
    name:str=''
    detail:str='Audio endpoint unavailable'

def check(hr,action):
    code=int(hr)&0xffffffff
    if code&0x80000000:raise OSError(f'{action}: HRESULT 0x{code:08X}')

def call(ptr,index,restype,argtypes,*args):
    if not ptr or not ptr.value:raise OSError('Null COM interface')
    table=C.cast(ptr,C.POINTER(C.POINTER(PTR))).contents
    fn=getattr(C,'WINFUNCTYPE',C.CFUNCTYPE)(restype,PTR,*argtypes)(table[index])
    return fn(ptr,*args)

def release(ptr):
    if ptr and ptr.value:
        try:call(ptr,2,U32,[])
        finally:ptr.value=None

class CoreAudioClient:
    def __init__(self,ole=None):
        if ole is None:
            if sys.platform!='win32':raise OSError('Windows Core Audio required')
            ole=C.WinDLL('ole32.dll',winmode=0x800)
            ole.CoInitializeEx.argtypes=[PTR,U32];ole.CoInitializeEx.restype=HR
            ole.CoUninitialize.argtypes=[];ole.CoUninitialize.restype=None
            ole.CoCreateInstance.argtypes=[C.POINTER(GUID),PTR,U32,C.POINTER(GUID),C.POINTER(PTR)];ole.CoCreateInstance.restype=HR
            ole.PropVariantClear.argtypes=[C.POINTER(PROPVARIANT)];ole.PropVariantClear.restype=HR
        self.ole=ole;self.enumerator=PTR();self.initialized=False
    def __enter__(self):
        hr=self.ole.CoInitializeEx(None,0)
        # Existing STA is usable; do not uninitialize an apartment we didn't initialize.
        if int(hr)&0xffffffff!=0x80010106:
            check(hr,'COM initialization');self.initialized=True
        try:
            check(self.ole.CoCreateInstance(C.byref(CLS_MM),None,CLSCTX_ALL,C.byref(IID_ENUM),C.byref(self.enumerator)),'Core Audio enumerator')
            if not self.enumerator.value:raise OSError('Core Audio enumerator unavailable')
            return self
        except Exception:
            self.__exit__(None,None,None);raise
    def __exit__(self,*exc):
        try:release(self.enumerator)
        finally:
            if self.initialized:self.ole.CoUninitialize();self.initialized=False
    def get_device(self,flow):
        # eRender=0 / eCapture=1. Multimedia is the normal endpoint volume,
        # console and communications are genuine fallbacks on unusual setups.
        errors=[]
        for role in (1,0,2):
            dev=PTR()
            try:
                hr=call(self.enumerator,4,HR,[I32,I32,C.POINTER(PTR)],flow,role,C.byref(dev))
                check(hr,'Get default endpoint')
                if dev.value:return dev,ROLE_NAMES[role]
            except Exception as exc:errors.append(str(exc))
            release(dev)
        collection=PTR();dev=PTR()
        try:
            check(call(self.enumerator,3,HR,[I32,U32,C.POINTER(PTR)],flow,1,C.byref(collection)),'Enumerate active endpoints')
            count=U32()
            check(call(collection,3,HR,[C.POINTER(U32)],C.byref(count)),'Count active endpoints')
            if count.value==1:
                check(call(collection,4,HR,[U32,C.POINTER(PTR)],0,C.byref(dev)),'Get active endpoint')
                if dev.value:return dev,'only active endpoint (not a Windows default)'
            if count.value>1:raise OSError(f'{count.value} active endpoints; choose a default in Windows Sound settings')
            raise OSError('No active endpoint; connect or enable a device in Windows Sound settings')
        except Exception as exc:
            release(dev)
            raise OSError(str(exc)+(' · '+errors[0] if errors and 'No active endpoint' in str(exc) else ''))
        finally:release(collection)
    def friendly_name(self,device):
        store=PTR();variant=PROPVARIANT()
        try:
            check(call(device,4,HR,[U32,C.POINTER(PTR)],0,C.byref(store)),'Device properties')
            check(call(store,5,HR,[C.POINTER(PROPERTYKEY),C.POINTER(PROPVARIANT)],C.byref(PKEY_NAME),C.byref(variant)),'Device name')
            # VT_LPWSTR 31, VT_BSTR 8. Both are Windows wide strings.
            if variant.vt in (31,8) and variant.value.pwszVal:
                return C.wstring_at(variant.value.pwszVal)[:150]
        except Exception:pass
        finally:
            try:self.ole.PropVariantClear(C.byref(variant))
            except Exception:pass
            release(store)
        return ''
    def endpoint(self,kind,changes):
        device=PTR();control=PTR()
        try:
            device,role=self.get_device(0 if kind=='output' else 1)
            name=self.friendly_name(device)
            check(call(device,3,HR,[C.POINTER(GUID),U32,PTR,C.POINTER(PTR)],C.byref(IID_VOLUME),CLSCTX_ALL,None,C.byref(control)),'Activate endpoint volume')
            errors=[]
            if (kind,'level') in changes:
                try:check(call(control,7,HR,[FLOAT,PTR],max(0.,min(1.,float(changes[(kind,'level')])/100.)),None),'Set endpoint volume')
                except Exception as exc:errors.append(str(exc))
            if (kind,'mute') in changes:
                try:check(call(control,14,HR,[I32,PTR],int(bool(changes[(kind,'mute')])),None),'Set endpoint mute')
                except Exception as exc:errors.append(str(exc))
            level=FLOAT();muted=I32()
            check(call(control,9,HR,[C.POINTER(FLOAT)],C.byref(level)),'Read endpoint volume')
            mute=None
            try:
                check(call(control,15,HR,[C.POINTER(I32)],C.byref(muted)),'Read endpoint mute');mute=bool(muted.value)
            except Exception as exc:errors.append(str(exc))
            detail='Windows Core Audio · '+role
            if errors:detail+=' · '+('; '.join(errors))
            return NativeEndpoint(max(0,min(100,round(level.value*100))),mute,name,detail)
        except Exception as exc:return NativeEndpoint(detail=str(exc))
        finally:release(control);release(device)

def native_audio_operation(changes):
    try:
        with CoreAudioClient() as client:
            return client.endpoint('output',changes),client.endpoint('microphone',changes)
    except Exception as exc:
        missing=NativeEndpoint(detail='Core Audio: '+str(exc))
        return missing,missing
