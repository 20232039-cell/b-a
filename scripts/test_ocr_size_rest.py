"""이어 읽기(select=size-rest)와 사이즈표 차례(size_order) 검사 — 그림을 받지도 글자를 읽지도 않는다. data/에는 쓰지 않는다."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

import ocr_detail_images as o


class SizeOrderTest(unittest.TestCase):
    def test_indust_detail_is_not_a_size_hint(self):
        # indust 103 — 예전 차례는 …_detail_01~03 을 먼저 읽고 3장에서 멈췄다. 표는 …_text_03 에 있다.
        b = "https://h/product/top/indust25top013_"
        cand = [b + n for n in ("main_01.jpg", "list_01.jpg", "detail_01.jpg", "detail_02.jpg", "detail_03.jpg",
                                "text_01.jpg", "text_03.jpg")] + ["https://h/product/2023/indust23_denim_03.jpg"]
        self.assertEqual([u.rsplit("_", 2)[-2] for u in o.read_order(cand, set())[:3]], ["detail"] * 3)
        got = o.size_order(cand, set())
        self.assertEqual(got[:3], [b + "text_01.jpg", b + "text_03.jpg", cand[-1]])
        self.assertEqual(sorted(got), sorted(cand))          # 빠지거나 겹치는 그림이 없다

    def test_raive_folder_named_detail_is_ignored(self):
        # raive — 폴더가 /detail/ 이라 예전 차례는 전부 힌트로 보고 앞에서부터 읽었다. 표는 …_I.jpg.
        b = "https://img.bstyle.kr/raive/detail/2026/VJ6WLA39_"
        cand = [b + n for n in ("00.jpg", "LB_01.jpg", "LB_02.jpg", "01.jpg", "D.jpg", "I.jpg")] + \
               ["https://img.bstyle.kr/raive/detail/2026/26WI_MODEL.jpg"]
        self.assertEqual(o.read_order(cand, set()), cand)
        self.assertEqual(o.size_order(cand, set())[0], b + "I.jpg")

    def test_last_image_before_clicked_images(self):
        # leterie — 눌러서 얻은 그림 3장이 소개컷이고 표는 맨 끝 그림.
        ex = [f"https://c/NNEditor/20240826/copy-{i}.jpg" for i in (1, 2, 3)]
        cand = ex + ["https://c/NNEditor/20240910/04.LR_IVORY_a.jpg", "https://c/NNEditor/20240912/04.LR_IVORY_b.jpg"]
        got = o.size_order(cand, set(ex))
        self.assertEqual(got[0], cand[-1])
        self.assertEqual(got[1:4], ex)

    def test_size_word_first_and_oversize_is_not(self):
        cand = ["https://h/a/oversize_tee_01.jpg", "https://h/a/10054910size.jpg", "https://h/a/z_03.jpg"]
        self.assertEqual(o.size_order(cand, set()), [cand[1], cand[2], cand[0]])

    def test_data_uri_has_no_name(self):
        cand = ["data:image/png;base64,c2l6ZWluZm8=", "https://h/a/1.jpg"]
        self.assertEqual(o.size_order(cand, set()), [cand[1], cand[0]])


class SizeRestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "data" / "crawl" / "ocr").mkdir(parents=True)
        self._saved = (o.ROOT, o.CRAWL_DIR, o.OCR_DIR, o.polite_get, o.ocr_bytes, o.too_small, o._has_size_table)
        o.ROOT, o.CRAWL_DIR, o.OCR_DIR = root, root / "data" / "crawl", root / "data" / "crawl" / "ocr"
        o.load_categories.cache_clear()
        self.root = root

        def img(no, i):
            return f"https://img.example/p{no}/{i:02d}.jpg"

        self.img = img
        prods = [
            # 1: 사이즈 없음 · 6장 중 뒤 3장(05·04·03)을 읽은 기록 → 남은 3장만
            dict(product_no=1, price=50000, source_url="u1", description="x" * 200, detail_images=[img(1, i) for i in range(6)]),
            # 2: 사이즈 있음 → 대상 아님
            dict(product_no=2, price=50000, source_url="u2", description="", detail_images=[img(2, i) for i in range(6)]),
            # 3: 사이즈 없음 · 기록 없음 · 설명이 길어 기본(short) 판에는 안 잡힌다 → 전부 남은 그림
            dict(product_no=3, price=50000, source_url="u3", description="x" * 200, detail_images=[img(3, i) for i in range(4)]),
            # 4: 사이즈 없음 · 다 읽음 → 대상 아님
            dict(product_no=4, price=50000, source_url="u4", description="", detail_images=[img(4, 0)]),
            # 5: 사람이 이미 옮겨 적음(manual_sizes.csv) → 대상 아님
            dict(product_no=5, price=50000, source_url="u5", description="", detail_images=[img(5, i) for i in range(4)]),
            # 6: 옷이 아님 → 대상 아님
            dict(product_no=6, price=50000, source_url="u6", description="", detail_images=[img(6, i) for i in range(4)]),
            # 7: 상품 목록(products_full.csv)에 없음(목록에서 뺀 잡화) → 대상 아님. 다른 갈래는 이런 것도 옷으로 친다.
            dict(product_no=7, price=50000, source_url="u7", description="", detail_images=[img(7, i) for i in range(4)]),
            # 8: 값 1,000원 이하(품절로 값이 0) → 대상 아님
            dict(product_no=8, price=0, source_url="u8", description="", detail_images=[img(8, i) for i in range(4)]),
        ]
        with (o.CRAWL_DIR / "t.jsonl").open("w", encoding="utf-8") as f:
            for p in prods:
                f.write(json.dumps(p) + "\n")
        recs = [
            dict(brand_slug="t", product_no=1, ocr_text="OLD", images=[{"url": img(1, i), "chars": 1} for i in (5, 4, 3)]),
            dict(brand_slug="t", product_no=4, ocr_text="", images=[{"url": img(4, 0), "chars": 0}]),
            dict(brand_slug="t", product_no=2, ocr_text="", images=[]),
        ]
        with (o.OCR_DIR / "t.jsonl").open("w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")
        (root / "data" / "product_sizes.json").write_text(json.dumps({"u2": {"sizes": {"총장": [60]}}}), encoding="utf-8")
        with (root / "data" / "manual_sizes.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["브랜드", "링크", "사이즈이름", "항목", "값", "왜", "부위", "품목"])
            w.writerow(["t", "u5", "F", "총장", "60", "", "", ""])
        with (root / "data" / "products_full.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["brand_slug", "product_no", "category"])
            for no in (1, 2, 3, 4, 5):
                w.writerow(["t", no, "Tops"])
            w.writerow(["t", 6, "Bags"])
            w.writerow(["t", 8, "Suiting"])
        self.fetched: list[str] = []

    def tearDown(self):
        (o.ROOT, o.CRAWL_DIR, o.OCR_DIR, o.polite_get, o.ocr_bytes, o.too_small, o._has_size_table) = self._saved
        o.load_categories.cache_clear()
        self.tmp.cleanup()

    def _run(self, max_images, table_at=None, fail=(), select="size-rest"):
        def get(url, delay, cdn_delay=None):
            self.fetched.append(url)
            return None if url in fail else b"x"

        o.polite_get = get
        o.too_small = lambda url, data: False
        o.ocr_bytes = lambda data, derule=False: "TXT"
        seen = {"n": 0}

        def has(text):
            return table_at is not None and text.count("TXT") >= table_at

        o._has_size_table = has
        out = self.root / "_parts"
        out.mkdir(exist_ok=True)
        r = o.process_brand("t", True, max_images, 0.0, lambda m: None, (0, 1), out, select)
        lines = [json.loads(l) for l in (out / "t.0.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        return r, {d["product_no"]: d for d in lines}

    def test_plan_counts_only_unread_images_of_sizeless_garments(self):
        r = o.process_brand("t", True, 2, 0.0, lambda m: None, (0, 1), None, "size-rest", plan_only=True)
        self.assertEqual((r["products"], r["images"]), (2, 4))          # 상품 1·3, 2장씩
        r = o.process_brand("t", True, 12, 0.0, lambda m: None, (0, 1), None, "size-rest", plan_only=True)
        self.assertEqual((r["products"], r["images"]), (2, 3 + 4))      # 남은 그림이 상한
        self.assertEqual(self.fetched, [])

    def test_reads_only_unread_and_appends(self):
        r, got = self._run(2)
        self.assertEqual(sorted(got), [1, 3])
        # 1번: 읽은 05·04·03 은 다시 안 받는다. 남은 00·01·02 중 맨 끝(02) → 뒤에서부터(01), 2장에서 멈춤.
        self.assertEqual([u for u in self.fetched if "/p1/" in u], [self.img(1, 2), self.img(1, 1)])
        self.assertEqual([im["url"] for im in got[1]["images"]],
                         [self.img(1, i) for i in (5, 4, 3, 2, 1)])
        self.assertEqual(got[1]["ocr_text"], "OLD\nTXT\nTXT")
        # 3번: 기록이 없던 옷 — 2장만.
        self.assertEqual(len(got[3]["images"]), 2)
        self.assertEqual(len(self.fetched), 4)                           # 상품 수 × 상한을 넘지 않는다(연장 없음)

    def test_stops_at_table_and_second_run_continues(self):
        _, got = self._run(3, table_at=1)
        self.assertEqual(len(got[1]["images"]), 4)                       # 3 + 1 — 표를 얻고 멈춤
        self.assertEqual(len(got[3]["images"]), 1)

    def test_failed_fetch_is_recorded_and_not_retried(self):
        bad = {self.img(3, 3), self.img(3, 2)}
        _, got = self._run(1, fail=bad)
        # 못 받은 그림은 images(=실제로 읽은 장수)가 아니라 skipped 에 적힌다.
        self.assertEqual([im["url"] for im in got[3]["images"]], [self.img(3, 1)])
        self.assertEqual(got[3]["skipped"], [{"url": self.img(3, 3), "why": "fetch"}, {"url": self.img(3, 2), "why": "fetch"}])
        self.assertNotIn("skipped", got[1])
        # 합친 뒤 다음 판 — 건너뛴 그림은 다시 두드리지 않는다.
        with (o.OCR_DIR / "t.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(got[3]) + "\n")
        r = o.process_brand("t", True, 5, 0.0, lambda m: None, (0, 1), None, "size-rest", plan_only=True)
        self.assertEqual((r["products"], r["images"]), (2, 3 + 1))

    def test_mat_rest_keeps_previous_text_and_reads_past_size_table(self):
        catalog = self.root / "data" / "products_full.csv"
        catalog.write_text(
            "brand_slug,product_no,category,source_url,status\n"
            "t,1,Suiting,u1,ON_SALE\nt,2,Tops,u2,ON_SALE\n"
            "t,3,Tops,u3,SOLD_OUT\nt,4,Tops,u4,ON_SALE\n"
            "t,5,Tops,u5,ON_SALE\nt,6,Bags,u6,ON_SALE\n",
            encoding="utf-8",
        )
        (self.root / "data" / "product_tags_full.json").write_text(
            json.dumps({"u1": {"mat": []}, "u2": {"mat": []}, "u3": {"mat": []},
                        "u4": {"mat": []}, "u5": {"mat": ["cotton"]}, "u6": {"mat": []}}),
            encoding="utf-8",
        )
        old = "A" * 12000
        ocr = o.OCR_DIR / "t.jsonl"
        with ocr.open("a", encoding="utf-8") as f:
            rec = {"product_no": 2, "ocr_text": old,
                   "images": [{"url": self.img(2, 5), "chars": 12000}],
                   "skipped": [{"url": self.img(2, 4), "why": "fetch"}]}
            f.write(json.dumps(rec) + "\n")
        plan = o.process_brand("t", True, 2, 0.0, lambda m: None, select="mat-rest", plan_only=True)
        self.assertEqual((plan["products"], plan["images"]), (2, 4))
        _, got = self._run(2, table_at=1, select="mat-rest")
        self.assertEqual(sorted(got), [1, 2])
        self.assertEqual([u for u in self.fetched if "/p2/" in u], [self.img(2, 3), self.img(2, 2)])
        self.assertEqual(got[2]["ocr_text"], old)
        self.assertEqual([im["text"] for im in got[2]["images"][1:]], ["TXT", "TXT"])
        self.assertEqual(got[2]["skipped"], rec["skipped"])

    def test_default_selection_ignores_long_description(self):
        # 기본(short) 판은 그대로다 — 설명이 긴 3번은 안 잡히고, 기록 있는 옷은 건너뛴다.
        r = o.process_brand("t", True, 3, 0.0, lambda m: None, (0, 1), None, "short", plan_only=True)
        self.assertEqual(r["products"], 3)                               # 5·6·7 (설명 짧고 기록 없음)


if __name__ == "__main__":
    unittest.main()
