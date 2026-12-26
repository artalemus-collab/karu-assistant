"""WakeWords.java (the phone's "hey Karu" check) against wakeword.py's: the same answers on the same phrases.

    cd ~/karu/taskd && . ~/android/env.sh && ~/karu/venv/bin/python test_wake_phone.py
"""
import json, os, subprocess, sys, tempfile
import config
import wakeword as w

PHRASES = ["hey karu", "Hey, Karu.", "Hei, Karu.", "He, Karu.", "Hay Karu", "Eh Karu", "Karu, play my workout playlist", "Karou", "Heikaru.", "Hikaru, what time is it?",
           "Hey, Karu. What time is it?", "okay karu", "ok karu", "hi karu", "um hey karu what time is it", "hey karoo", "hey caru", "hey karou", "hey flick", "Hey, karo.",
           "hey robin", "hei robin", "hey robyn", "what time is it", "play some jazz", "hello there", "", "[BLANK_AUDIO]", "(music)", "Thank you.", "hey", "the karu", "he is a good dog",
           "hey there", "hey carol", "hey google", "he told me", "Hey, Kiru!", "Hey, Karl.", "Hey, Paru, is nice.", "Hey, Kuro.", "Hey, Kari.", "A-Kara.", "hey click", "click on that", "caro is late",
           "Hé, Karu", "Hey Kàru", "Hey  Karu  now"]
SRC = config.root("android/app/src/main/java/net/karu/phone/WakeWords.java")
d = tempfile.mkdtemp()
pkg = os.path.join(d, "net/karu/phone"); os.makedirs(pkg)
open(os.path.join(pkg, "WakeWords.java"), "w").write(open(SRC, encoding="utf-8").read())
open(os.path.join(pkg, "Run.java"), "w").write("""package net.karu.phone;
public class Run { public static void main(String[] a) throws Exception {
  java.io.PrintStream o = new java.io.PrintStream(System.out, true, "UTF-8");
  for (String l : java.nio.file.Files.readAllLines(java.nio.file.Path.of(a[0]))) { String r = WakeWords.rest(l); o.println(r == null ? "-" : "+" + r); }
}}""")
lines = os.path.join(d, "in.txt"); open(lines, "w", encoding="utf-8").write("\n".join(PHRASES) + "\n")
subprocess.run(["javac", "-encoding", "UTF-8", "-d", d, os.path.join(pkg, "WakeWords.java"), os.path.join(pkg, "Run.java")], check=True)
out = subprocess.run(["java", "-cp", d, "net.karu.phone.Run", lines], check=True, capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
failed = 0
for t, got in zip(PHRASES, out):
    m = w.match(t, any_accent=True)
    want = "-" if m is None else "+" + m["rest"]
    ok = got == want
    failed += not ok
    print(("PASS " if ok else "FAIL ") + repr(t) + ("" if ok else f"   java {got!r}, python {want!r}"))
print("\nALL PASS" if not failed and len(out) == len(PHRASES) else f"\n{failed} FAILED")
sys.exit(1 if failed else 0)
