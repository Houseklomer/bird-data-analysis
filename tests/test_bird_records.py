import csv
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.bird_records import FileSpec, ImportDataError, Scan, iter_records, precheck_file


class BirdRecordTests(unittest.TestCase):
    def write_fixture(self, source, filename, rows, *, delimiter=",", quoting=csv.QUOTE_MINIMAL):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / filename
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            quotechar = None if quoting == csv.QUOTE_NONE else '"'
            csv.writer(file, delimiter=delimiter, quoting=quoting, quotechar=quotechar).writerows(rows)
        return FileSpec(path, filename, source, "Anser fabalis")

    def test_ebird_domestic_filter_keeps_original_numbers_and_literal_quotes(self):
        spec = self.write_fixture(
            "ebird", "ebird.txt",
            [
                ["GLOBAL UNIQUE IDENTIFIER", "OBSERVATION DATE", "LATITUDE", "LONGITUDE",
                 "OBSERVATION COUNT", "CATEGORY", "SCIENTIFIC NAME", "LOCALITY", "OTHER", ""],
                ["a", "2020-01-01", "30", "100", "1", " Domestic ", "Anser fabalis", "", "", ""],
                ["b", "2020-01-02", "", "", "X", "species", "Anser fabalis", '湖"区"', "sample", ""],
                ["c", "2020-01-03", "30", "100", "2147483648", "species", "Anser fabalis", "", "", ""],
            ],
            delimiter="\t",
            quoting=csv.QUOTE_NONE,
        )
        scan = Scan()
        records = list(iter_records(spec, scan))
        self.assertEqual(scan.totals(), (3, 2, 1))
        self.assertEqual(scan.sha256, hashlib.sha256(spec.path.read_bytes()).hexdigest())
        self.assertEqual([record["row_no"] for record in records], [2, 3])
        self.assertEqual(records[0]["locality"], '湖"区"')
        self.assertEqual(records[0]["extra"], {"OTHER": "sample"})
        self.assertEqual([record["count_raw"] for record in records], ["X", "2147483648"])
        self.assertTrue(all(record["individual_count"] is None for record in records))

    def test_movebank_csv_multiline_and_false(self):
        spec = self.write_fixture(
            "movebank", "track.csv",
            [
                ["event-id", "timestamp", "location-long", "location-lat", "study-name",
                 "individual-taxon-canonical-name", "individual-local-identifier", "visible", "comments"],
                ["1", "2020-01-01 00:00:00.000", "100", "30", "Kölzsch", "Anser fabalis",
                 "001", "false", "带逗号,\n也带换行"],
            ],
        )
        scan = Scan()
        records = list(iter_records(spec, scan))
        self.assertEqual(scan.study_key, "Kölzsch")
        self.assertEqual(scan.individuals, {"001"})
        self.assertEqual(scan.totals(), (1, 1, 0))
        self.assertIs(records[0]["visible"], False)
        self.assertEqual(records[0]["extra"]["comments"], "带逗号,\n也带换行")

    def test_invalid_coordinate_reports_original_record_number(self):
        spec = self.write_fixture(
            "movebank", "track.csv",
            [
                ["event-id", "timestamp", "location-long", "location-lat", "study-name",
                 "individual-taxon-canonical-name", "individual-local-identifier"],
                ["1", "2020-01-01", "100", "30", "study", "Anser fabalis", "001"],
                ["2", "2020-01-02", "181", "30", "study", "Anser fabalis", "001"],
            ],
        )
        with self.assertRaises(ImportDataError) as raised:
            precheck_file(spec, Scan())
        self.assertEqual((raised.exception.row_no, raised.exception.column), (2, "location-long"))

    def test_stopover_reaches_back_to_latest_departure(self):
        spec = self.write_fixture(
            "ecological_informatics", "stops.csv",
            [
                ["individual.local.identifier", "timestamp.arrival", "timestamp.departure",
                 "location.long", "location.lat", "duration", "radius", "stop.type"],
                ["001", "2020-01-01", "2020-01-10", "100", "30", "", "", "Stopover"],
                ["001", "2020-01-02", "2020-01-03", "100", "30", "", "", "Stopover"],
                ["001", "2020-01-04", "2020-01-05", "100", "30", "", "", "Stopover"],
                ["001", "2020-01-10", "2020-01-11", "100", "30", "", "", "Stopover"],
            ],
        )
        scan = Scan()
        precheck_file(spec, scan)
        self.assertEqual(scan.warnings["overlapping_stopover"], 2)
        self.assertEqual(scan.loaded_rows, 4)

    def test_lfs_pointer_is_rejected(self):
        spec = self.write_fixture("movebank", "pointer.csv", [])
        spec.path.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
        with self.assertRaisesRegex(ImportDataError, "Git LFS"):
            precheck_file(spec, Scan())


if __name__ == "__main__":
    unittest.main()
