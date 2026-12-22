from __future__ import annotations

import codecs
from pathlib import Path
import tempfile
import unittest

from wat_fra_report.source import SourceDecodeError, read_source_document


class SourceDocumentTests(unittest.TestCase):
    def test_decodes_utf16_bom_and_preserves_bytes(self) -> None:
        content = codecs.BOM_UTF16_LE + "source text".encode("utf-16-le")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.xml"
            path.write_bytes(content)
            document = read_source_document(path, xml=True)

        self.assertEqual("utf-16", document.encoding)
        self.assertEqual("source text", document.text)
        self.assertEqual(content, document.serialize())

    def test_rejects_non_ascii_xml_encoding_declaration(self) -> None:
        content = b'<?xml version="1.0" encoding="utf-\xff"?><root />'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.xml"
            path.write_bytes(content)
            with self.assertRaisesRegex(SourceDecodeError, "not ASCII"):
                read_source_document(path, xml=True)

    def test_rejects_unknown_declared_encoding(self) -> None:
        content = b'<?xml version="1.0" encoding="not-a-codec"?><root />'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.xml"
            path.write_bytes(content)
            with self.assertRaisesRegex(SourceDecodeError, "not-a-codec"):
                read_source_document(path, xml=True)

    def test_rejects_missing_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(FileNotFoundError, "Source file not found"):
                read_source_document(Path(directory) / "missing")


if __name__ == "__main__":
    unittest.main()
