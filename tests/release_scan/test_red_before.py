"""The tables of the record and comparison tests against two stubs: an observer that keeps only how a call ended, and a
comparison without rows. A row of a table that passes on both would pass on a scan that does nothing."""

import unittest

import test_every_difference_is_named
import test_how_a_call_ends
import test_issue_1720
import test_json_nodes
import test_rows_and_order
import test_the_remainder
import test_volatile
from tables import STUBS

TABLES = (test_every_difference_is_named, test_how_a_call_ends, test_issue_1720, test_json_nodes, test_rows_and_order, test_the_remainder, test_volatile)


def fails(case: object, stub: dict) -> bool:
    try:
        case.check(**stub)
    except AssertionError:
        return True
    return False


class RedBefore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.failed = {table.__name__: {case.name: {name for name, stub in STUBS.items() if fails(case, stub)} for case in table.CASES} for table in TABLES}

    def test_every_row_of_a_table_fails_on_a_stub(self):
        for table, rows in self.failed.items():
            self.assertTrue(rows, table)
            for row, stubs in rows.items():
                with self.subTest(f"{table}: {row}"):
                    self.assertTrue(stubs, "the row passes on both stubs")

    def test_every_table_fails_on_each_stub(self):
        for table, rows in self.failed.items():
            with self.subTest(table):
                self.assertEqual(set(STUBS), set().union(*rows.values()))


if __name__ == "__main__":
    unittest.main()
