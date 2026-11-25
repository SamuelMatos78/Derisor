"""Read-only startup detection: fake Steam process and isolated registry."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/'start.sh'
CODE=SCRIPT.read_text().split("<<'PY'\n",1)[1].split('\nPY\n)',1)[0]
APP=r'[Software\\Wine\\AppDefaults\\Balatro.exe\\DllOverrides]'


class StartupDetectionTests(unittest.TestCase):
    def detect(self,registry='',environment=b'',steam=True,missing=False):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'user.reg'
            if not missing:path.write_text(registry)
            def opened(name,*args,**kwargs):
                if str(name).endswith('/comm'):return io.StringIO('steam\n')
                if str(name).endswith('/environ'):return io.BytesIO(environment)
                raise AssertionError(name)
            output=io.StringIO()
            with patch('sys.argv',['-','127.0.0.1','8765',str(path)]),patch('os.listdir',return_value=['42'] if steam else []),patch('os.readlink',return_value='/usr/bin/steam'),patch('builtins.open',side_effect=opened),redirect_stdout(output):
                exec(compile(CODE,'start.sh:steam-detection','exec'),{})
            return output.getvalue().strip()

    def test_app_native_override_does_not_require_restarting_steam(self):
        self.assertEqual(self.detect(APP+'\n"winmm"="native,builtin"\n'),'running_with_app_override')

    def test_builtin_first_or_another_application_do_not_bypass_guard(self):
        self.assertEqual(self.detect(APP+'\n"winmm"="builtin,native"\n'),'running_without_override')
        self.assertEqual(self.detect(APP.replace('Balatro.exe','Other.exe')+'\n"winmm"="native,builtin"\n'),'running_without_override')

    def test_missing_registry_preserves_existing_guard(self):
        self.assertEqual(self.detect(missing=True),'running_without_override')

    def test_global_environment_override_and_stopped_steam_keep_original_paths(self):
        self.assertEqual(self.detect(environment=b'WINEDLLOVERRIDES=winmm=n,b\0'),'running_with_override')
        self.assertEqual(self.detect(APP+'\n"winmm"="native,builtin"\n',steam=False),'stopped')


if __name__=='__main__':unittest.main()
