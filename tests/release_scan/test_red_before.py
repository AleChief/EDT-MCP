"""The tables of the record and comparison tests against two stubs: an observer that keeps only how a call ended, and a
comparison without rows. A row of a table that passes on both would pass on a scan that does nothing.

The tables of the contract have two stubs of their own: a record that keeps nothing of an entry of tools/list, and the
same comparison without rows."""

import unittest

import test_contract_classes
import test_contract_nodes
import test_every_difference_is_named
import test_how_a_call_ends
import test_issue_1720
import test_json_nodes
import test_rows_and_order
import test_the_remainder
import test_volatile
from scanner.canon import digest
from tables import STUBS, no_rows

TABLES = (test_every_difference_is_named, test_how_a_call_ends, test_issue_1720, test_json_nodes, test_rows_and_order, test_the_remainder, test_volatile)
CONTRACT = (test_contract_classes, test_contract_nodes)
KEPT_NOTHING = {"tree": {}, "fc": digest({}), "fr": digest({})}
CONTRACT_STUBS = {"a record that keeps nothing of an entry": {"make": lambda entry: KEPT_NOTHING}, "a comparison without rows": {"judge": no_rows}}


def fails(case: object, stub: dict) -> bool:
    try:
        case.check(**stub)
    except AssertionError:
        return True
    return False


class RedBefore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.failed = {table.__name__: (stubs, {case.name: {name for name, stub in stubs.items() if fails(case, stub)} for case in table.CASES})
                      for tables, stubs in ((TABLES, STUBS), (CONTRACT, CONTRACT_STUBS)) for table in tables}

    def test_every_row_of_a_table_fails_on_a_stub(self):
        for table, (_, rows) in self.failed.items():
            self.assertTrue(rows, table)
            for row, stubs in rows.items():
                with self.subTest(f"{table}: {row}"):
                    self.assertTrue(stubs, "the row passes on both stubs")

    def test_every_table_fails_on_each_stub(self):
        for table, (stubs, rows) in self.failed.items():
            with self.subTest(table):
                self.assertEqual(set(stubs), set().union(*rows.values()))

    def test_a_row_of_the_contract_passes_on_a_stub_only_when_a_whole_tool_comes_or_goes(self):
        for table in CONTRACT:
            stubs, rows = self.failed[table.__name__]
            self.assertEqual({"tool-removed", "a new tool"} if table is test_contract_classes else set(), {row for row, failed in rows.items() if failed != set(stubs)})


if __name__ == "__main__":
    unittest.main()
