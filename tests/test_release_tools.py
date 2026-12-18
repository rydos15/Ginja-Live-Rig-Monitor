"""Fast release checks. No Windows devices, GUI, network or credentials needed."""
from pathlib import Path
import json, os, subprocess, sys, tempfile, unittest, zipfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from import_assets import import_images, report_assets, ALLOWLIST
from build_windows import sha256_file, zip_folder

class ReleaseTests(unittest.TestCase):
    def test_compile_all_source(self):
        for path in (ROOT/"src").glob("*.py"):
            with self.subTest(path=path.name):
                compile(path.read_bytes(),str(path),"exec")

    def test_asset_import_is_allowlisted(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);src=root/"input";out=root/"output"
            src.mkdir();(src/"tutorial").mkdir()
            png=b"\x89PNG\r\n\x1a\nTEST"
            for name in ("Ginja Head.png","Ginja Logo.png","Xbox_Controller.png","tutorial/01-trigger.png","unrecognized.png"):
                (src/name).write_bytes(png)
            (src/"settings.json").write_text('{"private":"never copy"}')
            self.assertEqual(set(import_images(src,out)),{"Ginja Head.png","Ginja Logo.png","Xbox_Controller.png","tutorial/01-trigger.png"})
            self.assertFalse((out/"settings.json").exists())
            self.assertFalse((out/"unrecognized.png").exists())
            self.assertFalse(report_assets(out)[0])

    def test_missing_asset_check(self):
        with tempfile.TemporaryDirectory() as d:
            required,missing=report_assets(Path(d))
            self.assertTrue(required);self.assertIn("Ginja Head.png",missing)

    def test_audio_probe_file_without_stdout(self):
        # Test the actual early entry path, with Windows audio devices simulated.
        with tempfile.TemporaryDirectory() as d:
            result=Path(d)/"probe.json"
            setup=r'''
import runpy,sys,types
for name in ('mido','psutil','sounddevice'):
    sys.modules[name]=types.ModuleType(name)
sys.modules['sounddevice'].query_devices=lambda:[{'name':'Fixture'}]
sys.modules['sounddevice'].query_hostapis=lambda:[{'name':'WASAPI fixture'}]
sys.argv=[sys.argv[1],'--audio-discovery-file',sys.argv[2]]
sys.stdout=None
runpy.run_path(sys.argv[0],run_name='__main__')
'''
            subprocess.run([sys.executable,"-c",setup,str(ROOT/"src/Ginja.py"),str(result)],check=True,timeout=20)
            data=json.loads(result.read_text())
            self.assertEqual(data["devices"][0]["name"],"Fixture")
            self.assertEqual(data["hosts"][0]["name"],"WASAPI fixture")

    def test_release_zip_keeps_runtime_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);app=root/"Ginja";app.mkdir();(app/"_internal").mkdir()
            (app/"Ginja.exe").write_bytes(b"MZ-test-fixture (not a runnable binary)")
            (app/"_internal/runtime.dat").write_bytes(b"fixture")
            target=root/"test.zip";zip_folder(app,target)
            with zipfile.ZipFile(target) as z:
                self.assertIsNone(z.testzip());self.assertIn("Ginja/Ginja.exe",z.namelist())
                self.assertIn("Ginja/_internal/runtime.dat",z.namelist())
            self.assertEqual(len(sha256_file(target)),64)

if __name__=="__main__":
    unittest.main()
