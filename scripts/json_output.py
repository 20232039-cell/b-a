"""큰 JSON을 한 문자열로 만들지 않고 저장한다."""
import json
import shutil
import tempfile


def write_json(path, data, *, exclusive=False, **options):
    # JSON이나 글자 인코딩이 잘못되어도 기존 파일을 열기 전에 알아낸다.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", dir=path.parent) as staged:
        json.dump(data, staged, ensure_ascii=False, **options)
        staged.seek(0)
        with path.open("x" if exclusive else "w", encoding="utf-8") as target:
            shutil.copyfileobj(staged, target)
