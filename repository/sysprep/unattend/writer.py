from pathlib import Path


def write_unattend(xml, path, private=False):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if private:
        from sysprep.answer_file import write_private
        write_private(xml, target)
        return
    target.write_text(xml, encoding="utf-8")
