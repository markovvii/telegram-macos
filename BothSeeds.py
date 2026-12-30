"""Install both independently guarded offline samples in the same full-app checkout."""
from pathlib import Path
import subprocess as sp
import sys
import TopicFixture as topics
import TodoFixture as todos

assert topics.BLOBS == todos.BLOBS
assert topics.TOOLS == todos.TOOLS

def install(source):
    result = topics.transform(source, False)
    steps = list(todos.edits())
    for name, old, new in steps:
        if name == topics.STRESS and "let messages = (1 ..." in old:
            other = next(x for n, x, _ in topics.edits() if n == name and x == old)
            before = next(x for n, o, x in topics.edits() if n == name and o == other)
            new = before.replace(" : (1 ...", " : " + new.strip().split(" = ", 1)[1].split("(1 ...", 1)[0] + "(1 ...")
            assert "topicMessages(transaction, peer)" in new and "todoMessages(peer)" in new
            old = before
        assert result[name].count(old) == 1, (name,old[:100])
        result[name] = result[name].replace(old,new,1)
    return result

def main():
    root = Path(sys.argv[1]).resolve()
    for name in topics.BLOBS:
        path=root/name
        assert path.resolve()==path and path.is_file() and path.stat().st_nlink==1
    original = {name:(root/name).read_text() for name in topics.BLOBS}
    files=install(original)
    for name,text in files.items():
        assert text!=original[name]
        sp.run(["swiftc","-frontend","-parse","-DSAMPLE_ACCOUNT","-target","x86_64-unknown-linux-gnu","-"],input=text.encode(),check=True)
    if "--apply" in sys.argv:
        assert sys.platform=="linux"
        for name,text in files.items():
            (root/name).write_text(text)

if __name__=="__main__":
    main()
