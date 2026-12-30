from pathlib import Path
import sqlite3
import tempfile
import unittest
import merchant as m


class Merchant(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"state.db"

    def advance(self, n):
        return [m.update(self.db, i, m.STEPS[i]) for i in range(n+1)]

    def test_full_history(self):
        results = self.advance(6)
        self.assertEqual([(r["received"], r["confirmed"], r["paid"]) for r in results],
                         [(0,0,False),(60,0,False),(100,60,False),(100,100,True),
                          (60,60,False),(100,60,False),(100,100,True)])
        fork = results[4]
        self.assertEqual((fork["action"], fork["ancestor"], fork["detached"], fork["attached"]),
                         ("reconcile", 1, 2, 1))
        for i, r in enumerate(results):
            for row in r["observations"]:
                self.assertEqual(row["snapshot"], m.TIPS[i])
                self.assertEqual(row["block"], m.STEPS[i][row["height"]]["hash"])
        self.assertEqual(results[5]["observations"][1]["block"], m.Y["hash"])

    def test_restart(self):
        self.advance(3)
        m.crash(self.db)
        self.assertTrue(m.update(self.db, 3, m.STEPS[3])["paid"])
        self.assertFalse(m.update(self.db, 4, m.STEPS[4])["paid"])
        self.assertEqual(m.update(self.db, 4, m.STEPS[4])["action"], "same")

    def test_anchor_and_revision(self):
        self.advance(3)
        for rev, path in [(4,m.STEPS[2]),(2,m.STEPS[2]),(5,m.STEPS[5])]:
            with self.assertRaises(ValueError):
                m.update(self.db, rev, path)
        self.assertTrue(m.update(self.db, 3, m.STEPS[3])["paid"])

    def test_corrupt_checkpoint(self):
        self.advance(1)
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE state SET tip='incorrect'")
        with self.assertRaisesRegex(ValueError, "corrupt"):
            m.update(self.db, 2, m.STEPS[2])

    def test_changed_content(self):
        with self.assertRaisesRegex(ValueError, "contents"):
            m.verify([m.G,dict(m.A, outputs=[])],m.TIPS[1],{})

    def test_gap_fork_and_network(self):
        for path in [[m.G,m.B],[m.G,m.A,m.X,m.C],[m.G,dict(m.A,chain="wrong")]]:
            with self.assertRaises(ValueError):
                m.verify(path,path[-1]["hash"],{})

    def test_duplicate_same_block_and_across_blocks(self):
        out = m.output("alpha",60)
        for prefix, outputs in [([m.G],[out,out]),([m.G,m.A],[out])]:
            b = m.block(prefix[-1],outputs)
            with self.assertRaisesRegex(ValueError,"duplicate"):
                m.verify(prefix+[b],b["hash"],{})

    def test_orphan_cannot_change_value_or_destination(self):
        for o in [m.output("beta",41),m.output("beta",40,address="other")]:
            known = {}
            m.verify(m.STEPS[3],m.TIPS[3],known)
            b = m.block(m.X,[o])
            with self.assertRaisesRegex(ValueError,"contradictory"):
                m.verify([m.G,m.A,m.X,b],b["hash"],known)

    def test_distinct_indices_and_unrelated_credit(self):
        b = m.block(m.G,[m.output("t",60),m.output("t",40,1),m.output("t",500,2,"other")])
        c = m.block(b)
        r = m.transition([m.G],[m.G,b,c],c["hash"],{})
        self.assertEqual(r["confirmed"],100)

    def test_same_height_confirmation_loss(self):
        b = m.block(m.A,tag="empty")
        c = m.block(b,[m.output("beta",40)])
        r = m.transition(m.STEPS[3],[m.G,m.A,b,c],c["hash"],{})
        self.assertEqual((r["received"],r["confirmed"],r["paid"]), (100,60,False))

    def test_invalid_amounts(self):
        for amount in [True,0,-1,1.2,m.MAX+1]:
            b = m.block(m.G,[m.output("bad",amount)])
            with self.assertRaisesRegex(ValueError,"invalid output"):
                m.verify([m.G,b],b["hash"],{})

    def test_native_overflow(self):
        b = m.block(m.G,[m.output("one",m.MAX),m.output("two",1)])
        with self.assertRaisesRegex(ValueError,"evaluation failure"):
            m.transition([m.G],[m.G,b],b["hash"],{})


if __name__ == "__main__":
    unittest.main()
