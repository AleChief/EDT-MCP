"""The reference configuration the scan imports: every build is asked about the same files."""

import os
import runpy
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path

from scanner import fixture

HERE = Path(__file__).resolve().parent
LISTED = HERE / "scanner" / "fixture.sha256"


def manifest_of_a_new_process(seed: str) -> str:
    """The manifest as another process makes it, with its own order of sets and dicts."""
    made = subprocess.run([sys.executable, "-c", "import sys\nfrom scanner import fixture\nsys.stdout.buffer.write(fixture.manifest().encode('utf-8'))"],
                          cwd=HERE, env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, timeout=60, check=True)
    return made.stdout.decode("utf-8")


class Fixture(unittest.TestCase):
    def test_the_files_are_the_listed_ones(self):
        # After a deliberate change run scanner/fixture.py: every kept baseline is scanned anew then.
        self.assertEqual(LISTED.read_text(encoding="utf-8"), fixture.manifest())

    def test_the_manifest_is_written_again_by_the_oldest_python_the_scan_runs_on(self):
        written = {}

        def write_text(path, data, encoding=None, errors=None):  # Path.write_text of Python 3.9: `newline` came with 3.10
            written[path] = data.encode(encoding)

        def write_bytes(path, data):
            written[path] = data

        with unittest.mock.patch.object(Path, "write_text", write_text), unittest.mock.patch.object(Path, "write_bytes", write_bytes):
            runpy.run_path(fixture.__file__, run_name="__main__")  # python scanner/fixture.py
        written = {Path(path).resolve(): data for path, data in written.items()}  # the tests may be reached through a link
        self.assertEqual({LISTED: fixture.manifest().encode("utf-8")}, written, "the same bytes on every system: no line end is rewritten")

    def test_two_runs_of_the_generator_write_the_same_bytes(self):
        self.assertEqual(manifest_of_a_new_process("1"), manifest_of_a_new_process("2"))
        self.assertEqual(fixture.manifest(), manifest_of_a_new_process("3"))

    def test_the_generated_types_have_ids_of_their_own(self):
        # EDT gives a type without an id a new one at every import, and every answer about the object names it.
        catalog = fixture.layout()["cf/Catalogs/Контрагенты.xml"].decode("utf-8")
        self.assertNotIn("<InternalInfo/>", catalog)
        self.assertRegex(catalog, r'<xr:GeneratedType name="CatalogRef\.Контрагенты" category="Ref">\s*<xr:TypeId>[0-9a-f-]{36}</xr:TypeId>\s*<xr:ValueId>[0-9a-f-]{36}</xr:ValueId>')


if __name__ == "__main__":
    unittest.main()
