"""Tests for drive.py (who may see and change what in the drive). Pure rules: a temp drive_shares.json, no Filebrowser.

    cd ~/karu/taskd && ~/karu/venv/bin/python test_drive.py
"""
import os, tempfile
import drive

drive.FILE = os.path.join(tempfile.mkdtemp(prefix="karu-drive-test-"), "drive_shares.json")
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + (f"   [{detail}]" if detail and not ok else ""))


R, L, W = drive.can_read, drive.can_list, drive.can_write
check("owners by folder", [drive.owner(p) for p in ("/Alex/a.pdf", "/Robin", "/Home/x", "/", "/Other/y")] == ["owner", "partner", "home", "home", "home"])
check("your own folder is yours", R("owner", "/Alex/tax.pdf") and R("partner", "/Robin/a/b.txt"))
check("private by default: not the other", not R("partner", "/Alex/tax.pdf") and not R("owner", "/Robin/a/b.txt"))
check("not the dashboard either", not R("home", "/Alex/tax.pdf"))
check("Home's is everyone's", all(R(u, "/Home/Cottage/manual.pdf") for u in ("owner", "partner", "home")))
check("the root is listed to all", all(L(u, "/") for u in ("owner", "partner", "home")))

check("only the owner sets a level", not drive.set_level("partner", "/Alex/Recipes", "all") and not drive.set_level("home", "/Home/x", "all"))
check("not a level that isn't one", not drive.set_level("owner", "/Alex/Recipes", "public"))
check("Alex shares a folder with Home", drive.set_level("owner", "/Alex/Recipes", "home"))
check("home: the dashboard reads inside it", R("home", "/Alex/Recipes/soup.txt") and not R("partner", "/Alex/Recipes/soup.txt"))
check("all: Robin reads inside it", drive.set_level("owner", "/Alex/Recipes", "all") and R("partner", "/Alex/Recipes/soup.txt"))
check("a file inside can be private again", drive.set_level("owner", "/Alex/Recipes/secret.txt", "private") and not R("partner", "/Alex/Recipes/secret.txt") and R("partner", "/Alex/Recipes/soup.txt"))
check("the same as its folder: nothing of its own kept", drive.set_level("owner", "/Alex/Recipes/soup.txt", "all") and "/Alex/Recipes/soup.txt" not in drive._load())
check("the rest of Alex's stays private", not R("partner", "/Alex/tax.pdf") and not R("partner", "/Alex"))
check("but /Alex is listed to Robin, as the way to Recipes", L("partner", "/Alex") and not L("partner", "/Alex/Bank"))
check("not to the dashboard if nothing is shared with Home", not L("home", "/Robin"))

items = [{"path": "/Alex/Recipes", "dir": True}, {"path": "/Alex/tax.pdf", "dir": False}, {"path": "/Alex/Bank", "dir": True}]
seen = drive.filter_items("partner", items)
check("Robin sees only Recipes in /Alex", [x["path"] for x in seen] == ["/Alex/Recipes"], seen)
check("...with whose it is and its level, not hers to move", seen[0]["owner_name"] == "Alex" and seen[0]["share"] == "all" and not seen[0]["mine"], seen)
mine = drive.filter_items("owner", items)
check("Alex sees all three, his to move", len(mine) == 3 and all(x["mine"] for x in mine) and mine[1]["share"] == "private", mine)
check("Home's items: shown as everyone's, nobody's button", drive.describe("owner", "/Home/x") == {"owner": "home", "owner_name": "Home", "share": "all", "mine": False})

check("write: your own folder and Home", W("owner", "/Alex/Docs") and W("partner", "/Home/Cottage") and W("home", "/Home"))
check("write: not another's, even shared", not W("partner", "/Alex/Recipes") and not W("home", "/Alex/Recipes"))
check("write: never the root", not W("owner", "/"))
check("a write outside the folders lands in your own", drive.place("owner", "/Phone") == "/Alex/Phone" and drive.place("partner", "/") == "/Robin")
check("a write inside the folders stays put", drive.place("owner", "/Home/Cottage") == "/Home/Cottage" and drive.place("owner", "/Robin/x") == "/Robin/x")
check("unknown viewer: nothing", not R("bob", "/Home/x") and not W("bob", "/Home"))

print(f"\n{'ALL PASS' if not failed else f'{failed} FAILED'}")
raise SystemExit(1 if failed else 0)
