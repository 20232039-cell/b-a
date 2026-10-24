"""혼용률이 비어 있던 옷의 표기 유형(2026-12-09 전수) — 받는 것과 계속 비우는 것. 저장된 원문 표본만 쓴다(네트워크 · data 쓰기 없음)."""
import unittest

import product_desc as desc


def group(part, *values):
    return {"p": part, "v": [list(v) for v in values]}


class MaterialGapsTest(unittest.TestCase):
    def assertMix(self, text, expected, ocr=False):
        self.assertEqual(desc.mix(text, ocr)[0], expected, text)

    def test_percent_unit_after_label(self):
        # lamerei · gongdreen — 이름표 뒤 「(%)」
        self.assertMix('Model Size 혼용률(%) Nylon 82, Span 18 안감 - Polyester 92, Span 8 유의사항',
                       [group('', ('나일론', 82), ('스판덱스', 18)), group('안감', ('폴리에스터', 92), ('스판덱스', 8))])
        self.assertMix('Fabric Care 혼용률 (%) Polyester 92 Span 8 Lining Polyester 100 세탁방법',
                       [group('', ('폴리에스터', 92), ('스판덱스', 8)), group('안감', ('폴리에스터', 100))])
        self.assertMix('MATERIAL(%)\nCOTTON 80 PAPER 20\nMODEL FITTING SIZE', [group('', ('코튼', 80), ('종이', 20))], ocr=True)

    def test_bare_runs_without_label(self):
        # 서로 다른 섬유 둘 이상 + 합 100 — 이름표가 없어도 받는다(매장 글만)
        self.assertMix('핏 - 기본 Model Size Rayon 59 Nylon 26 Linen 15 세탁방법 드라이클리닝',
                       [group('', ('레이온', 59), ('나일론', 26), ('린넨', 15))])
        self.assertMix('활용도 높은 제품입니다. DETAILS COTTON 96 SPAN 4 (DRY CLEAN/COLD WASH)',
                       [group('', ('코튼', 96), ('스판덱스', 4))])
        self.assertMix('Fabric Info 텐셀72 폴리28 신축성-없음｜계절감-여름', [group('', ('텐셀', 72), ('폴리에스터', 28))])
        self.assertMix('아이템입니다.[POLYESTER 75 RAYON 21 SPAN 4] [MADE IN KOREA]',
                       [group('', ('폴리에스터', 75), ('레이온', 21), ('스판덱스', 4))])
        self.assertMix('COTTON 97, SPAN 3% 1. 뒤집어 단독 찬물 손세탁', [group('', ('코튼', 97), ('스판덱스', 3))])
        self.assertMix('오버핏 실루엣 Cotton 100 / Nylon 65, Polyester 35 제품 정보가 등록되지 않았습니다.',
                       [group('원단 1', ('코튼', 100)), group('원단 2', ('나일론', 65), ('폴리에스터', 35))])
        # 합이 100 이 아니거나, 두 부위가 이름 없이 붙었거나, 곁에 다른 벌의 혼용률이 있으면 비운다
        self.assertMix('DETAILS POLYESTER 45 COTTON 47 NYLON 8 POLYESTER 100 (DRY CLEAN', [])
        self.assertMix('SIZE GUIDE FABRIC cm 총장 허리 면 33 폴리에스터 11 XS 34 325', [])
        self.assertMix('-FABRIC-SOLID - COTTON 100STRIPE - COTTON 96 + SPAN 4-WASHING-', [])
        self.assertMix('Nylon 55 polyseste 55 은은한 광택', [])
        # 그림 글은 치수표 숫자가 섞이므로 이름표 없는 맨 숫자를 받지 않는다
        self.assertMix('모델 착용\nRayon 59 Nylon 26 Linen 15\n세탁방법', [], ocr=True)

    def test_single_bare_fiber_needs_boundary(self):
        self.assertMix('다양한 스타일링 가능 Nylon 100 제품 정보가 등록되지 않았습니다. 사이즈 가이드', [group('', ('나일론', 100))])
        self.assertMix('DETAILS COTTON100 (DRY CLEAN/COLD WASH/WASH SEPARATELY)', [group('', ('코튼', 100))])
        self.assertMix('Detail Cotton 100 Size information 상세 사이즈는 단면 기준입니다.', [group('', ('코튼', 100))])
        self.assertMix('SIDE FASTEN DENIM PANTS - cotton 100 - 양 옆 솔기 라인에 리벳', [group('', ('코튼', 100))])
        # 상품명 · 문장 속 「섬유 100」은 혼용률이 아니다
        self.assertMix('상품명 (WOMENS) Lambskin 100 rider 영문상품명 우먼스 램스킨 100 라이더 자켓', [])
        self.assertMix('Payment information COTTON 100 모자이크-블러 처리된 타이포 프린트', [])
        self.assertMix('코튼 100 원사를 사용해 부드럽습니다', [])

    def test_number_first_after_label(self):
        # mystephenm 「COMPOSITION OUTSHELL 95 Cotton 5 Spadex」 · kiimuir 그림 글
        self.assertMix('- 로고 와펜 디테일 + COMPOSITION OUTSHELL 95 Cotton 5 Spadex',
                       [group('겉감', ('코튼', 95), ('스판덱스', 5))])
        self.assertMix('+ COMPOSITION OUTSHELL 80 Acrylic 10 Rayon 10 Wool - 상품을 수령한 날로부터',
                       [group('겉감', ('아크릴', 80), ('레이온', 10), ('울', 10))])
        self.assertMix('Fabric\nOutshell: 51 Wool, 33 Poly 16 Nylon/ Lining: 100 Poly\n',
                       [group('겉감', ('울', 51), ('폴리에스터', 33), ('나일론', 16)), group('안감', ('폴리에스터', 100))], ocr=True)
        # 이름표의 번호를 숫자로 읽지 않는다
        self.assertMix('Shell 1 Cotton 100% Shell 2 Polyester 100% Lining Cotton 100%',
                       [group('겉감 1', ('코튼', 100)), group('겉감 2', ('폴리에스터', 100)), group('안감', ('코튼', 100))])
        self.assertMix('COMPOSITION OUTSHELL 95 Cotton 15 Spandex', [])

    def test_numbered_material_titles(self):
        self.assertMix('Product Information 소재1: 면 100% 소재2: 폴리에스터100% 컬러: 워시드 블랙',
                       [group('원단 1', ('코튼', 100)), group('원단 2', ('폴리에스터', 100))])
        self.assertMix('Composition\nMaterial 1 : Polyester 72%, Rayon 24%, Spandex 4%\nMaterial 2 : Polyester 65%, Rayon 30%, Spandex 5%\nSize Chart',
                       [group('원단 1', ('폴리에스터', 72), ('레이온', 24), ('스판덱스', 4)),
                        group('원단 2', ('폴리에스터', 65), ('레이온', 30), ('스판덱스', 5))], ocr=True)
        self.assertMix('MATERIAL (COMBO 1) MODAL 70% POLYESTER 30% (COMBO 2) MODAL 75% POLYESTER 25% SIZE GUIDE',
                       [group('원단 1', ('모달', 70), ('폴리에스터', 30)), group('원단 2', ('모달', 75), ('폴리에스터', 25))])
        self.assertMix('MATERIAL [MAIN] RAYON 94% SPAN 6% [COMBI] COTTON 100%',
                       [group('겉감', ('레이온', 94), ('스판덱스', 6)), group('배색', ('코튼', 100))])
        self.assertMix('Read More -Yarn 1 : Cotton 90%, Nylon 10% -Yarn 2 : Cotton 100% -Cow Horn Button',
                       [group('원단 1', ('코튼', 90), ('나일론', 10)), group('원단 2', ('코튼', 100))])
        # 「소재 100% 면」의 100 은 번호가 아니다
        self.assertMix('소재 100% 면', [group('', ('코튼', 100))])
        # 색마다 다른 혼용률은 계속 비운다
        self.assertMix('- 혼용율 1 : [에크루] 아크릴 77%, 나일론 9%, 폴리에스터 6%, 울 8%, [그레이] 아크릴 80%, 울 20% '
                       '- 혼용율 2 : 아크릴 80%, 울 20%', [])

    def test_new_part_names(self):
        self.assertMix('COMPOSITION FABRIC surface : polyester 92, span 8 lining : polyester 70, wool 30 ONLY DRY CLEANING',
                       [group('겉감', ('폴리에스터', 92), ('스판덱스', 8)), group('안감', ('폴리에스터', 70), ('울', 30))])
        self.assertMix('FABRIC shell : polyester 93% , span 7% fur : polyester 70% , acrylic 30%',
                       [group('겉감', ('폴리에스터', 93), ('스판덱스', 7)), group('퍼', ('폴리에스터', 70), ('아크릴', 30))])
        self.assertMix('SHELL : COTTON 100% LINGING : POLYESTER 65% COTTON35% 1. 단독 드라이클리닝',
                       [group('겉감', ('코튼', 100)), group('안감', ('폴리에스터', 65), ('코튼', 35))])
        self.assertMix('[ 소재 ] 바디1(플리스) - 100% 폴리에스터 바디2 - 100% 코튼 [ 디테일 ]',
                       [group('겉감 1', ('폴리에스터', 100)), group('겉감 2', ('코튼', 100))])
        self.assertMix('Fabric\nOUTER FABRIC 겉감: COTTON 면 100%\nLAYERED FABRIC 배색 : COTTON 면 96% POLYURETHANE 폴리우레탄 4%\nSize',
                       [group('겉감', ('코튼', 100)), group('배색', ('코튼', 96), ('스판덱스', 4))], ocr=True)
        # 「… back outer pocket FABRIC : POLYESTER 100%」(goyowear)의 pocket 은 부위 이름표가 아니다 · 「Button down collar Cotton 100%」도
        self.assertMix('Logo point label at the bottom of the back outer pocket FABRIC : POLYESTER 100% COLOR : DARK BEIGE',
                       [group('', ('폴리에스터', 100))])
        self.assertMix('Front center and sleeve buttons Button down collar Cotton 100% Made in Vietnam', [group('', ('코튼', 100))])
        self.assertMix('FABRIC SHELL(FACE) : COTTON 68%, NYLON 32% SHELL(BACK) : POLYESTER 100% LINING : POLYESTER 52%, NYLON 48% SIZE',
                       [group('', ('코튼', 68), ('나일론', 32)), group('겉감', ('폴리에스터', 100)), group('안감', ('폴리에스터', 52), ('나일론', 48))])
        self.assertMix('FABRIC SHEEL 1 : RAYON 100% SHEEL 2 : POLYESTER 100% CARE ONLY DRY CLEANING',
                       [group('겉감 1', ('레이온', 100)), group('겉감 2', ('폴리에스터', 100))])
        # 부위 이름 뒤 괄호 속 「퍼」는 풀이다
        self.assertMix('Fabric - 겉감 (퍼) : 울 100% - 안감 (스웨이드) : 폴리에스터 100% Detail',
                       [group('겉감', ('울', 100)), group('안감', ('폴리에스터', 100))])
        # 모르는 이름표가 낀 줄은 계속 비운다
        self.assertMix('OUTSHELL : Polyester 52% Viscose 48% LINING : Polyester 100% 3M THINSULATE : Polyester 100% Care', [])

    def test_glued_numbers_and_labels(self):
        self.assertMix('Detail Cotton 95Span 5 Size information', [group('', ('코튼', 95), ('스판덱스', 5))])
        self.assertMix('DESCRIPTION Outshell : Cotton 97, Elastane 3Lining : Nylon 100 SIZE GUIDE',
                       [group('겉감', ('코튼', 97), ('스판덱스', 3)), group('안감', ('나일론', 100))])
        self.assertMix('DESCRIPTION 겉감 1 (Outshell 1) : Tensel 69 Rayon 29 Polyurethan 2겉감 2 (Outshell 2) : Polyester 70 Rayon 30'
                       '안감 (Lining) : Nylon 100 산간벽지나 도서지방은',
                       [group('겉감 1', ('텐셀', 69), ('레이온', 29), ('스판덱스', 2)),
                        group('겉감 2', ('폴리에스터', 70), ('레이온', 30)), group('안감', ('나일론', 100))])
        self.assertMix('I Color : SkyI FabricNylon 30%Polyester 30%Wool 15%Viscose Rayon 15%Acrylic 10%DRY CLEANDO NOT BLEACH',
                       [group('', ('나일론', 30), ('폴리에스터', 30), ('울', 15), ('레이온', 15), ('아크릴', 10))])
        # 「2way」 「3E」 같은 낱말 속 숫자는 그대로 건너뛴다
        self.assertMix('COTTON 2way 스트레치', [])

    def test_typos_and_new_names(self):
        self.assertMix('Materials Wool 6%, Acr 68%, Poly 12%, Nylon 11%, Span 3% Color & size',
                       [group('', ('울', 6), ('아크릴', 68), ('폴리에스터', 12), ('나일론', 11), ('스판덱스', 3))])
        self.assertMix('MODAL 63% NYLON 35% POLYURATAN 02% SIZE GUIDE',
                       [group('', ('모달', 63), ('나일론', 35), ('스판덱스', 2))])
        self.assertMix('- 소재 95% Cotton, 5% Polyuerthane - 사이즈 가이드', [group('', ('코튼', 95), ('스판덱스', 5))])
        self.assertMix('FABRIC 1 (OUTER FABRIC) : COTTON 52% POLYESTSER 48% FABRIC 2 (RIB FABRIC) : COTTON 60% POLYESTSER 34% SAPN 6% VINTAGE',
                       [group('겉감', ('코튼', 52), ('폴리에스터', 48)),
                        group('원단 2', ('코튼', 60), ('폴리에스터', 34), ('스판덱스', 6))])
        self.assertMix('WOOL 70% SURI ALPACA 15% NYLON 15% LINING _ POLYESTER 100% SIZE GUIDE',
                       [group('', ('울', 70), ('알파카', 15), ('나일론', 15)), group('안감', ('폴리에스터', 100))])
        self.assertMix('Read More - Hemp 13%, Cotton 74%, Nylon 13% - Nut Button',
                       [group('', ('헴프', 13), ('코튼', 74), ('나일론', 13))])
        self.assertMix('Fabric : Wool 60% Poly 30% Zentra 10%', [group('', ('울', 60), ('폴리에스터', 30), ('ZENTRA', 10))])
        self.assertMix('혼용률 : POLYESTER 56% METAL 24% NYLON 20% 제조자', [group('', ('폴리에스터', 56), ('메탈섬유', 24), ('나일론', 20))])
        self.assertMix('겉감 : 폴리에스터 52%, 버진울 43%, 엘라스테인 5% Model is 186cm',
                       [group('겉감', ('폴리에스터', 52), ('울', 43), ('스판덱스', 5))])
        self.assertMix('겉감 Super High-density Egyptian Cotton Drill 100% ECP 범위 머신 세탁', [group('', ('코튼', 100))])
        self.assertMix('MATERIAL / CARE Alpaca Hair 23%, Wool 21%, Nylon 32%, Polyester 21%, Polyurethan 3% -단독',
                       [group('', ('알파카', 23), ('울', 21), ('나일론', 32), ('폴리에스터', 21), ('스판덱스', 3))])
        # 짧은 이름은 한 글자 차이로 맞추지 않는다(매장 글) · 원단 상품명은 섬유가 아니다
        self.assertEqual(desc._mix_fiber(['model']), None)
        self.assertEqual(desc._mix_fiber(['liner']), None)
        self.assertEqual(desc._mix_fiber(['polymer']), None)
        self.assertMix('Fabric : Cotton 72% Sorona 28%', [])
        self.assertMix('fabric - rayon 74% elite 26% washing', [])

    def test_down_ratio_only_as_filling(self):
        self.assertMix('소재 SHELL : NYLON 100% LINING : NYLON 100% FILLING : DUCK 90:10 제조사 : 주식회사',
                       [group('겉감', ('나일론', 100)), group('안감', ('나일론', 100)), group('충전재', ('다운', 90), ('깃털', 10))])
        self.assertMix('Shell : Nylon 100% Lining : Polyester 100% Insulation : European Goose Down 80/20 제조사',
                       [group('겉감', ('나일론', 100)), group('안감', ('폴리에스터', 100)), group('충전재', ('다운', 80), ('깃털', 20))])
        self.assertMix('얼라이드 다운(Allied Down)의 구스 다운(GOOSE 90:10)을 사용했습니다.', [])
        self.assertMix('* 구스 다운 90/10 사용 * 필파워(충전도) 700', [])
        self.assertMix('FILLING : DUCK 70:20', [])
        self.assertMix('덕 다운 90 / 깃털 10, 필 파워 650, 전면 스트링 포켓', [])
        # 비율만 홀로 선 줄은 옆의 겉감을 버리게 하지 않는다(예전 결과 그대로)
        self.assertMix('- Ykk 스냅 - Filling : Goose 90:10 / Fill Power : 650-700 더 보기 소재 Polyamide 100% 케어',
                       [group('', ('나일론', 100))])

    def test_ocr_junk_between_fiber_and_percent(self):
        # mardi-mercredi — 한글 섬유 이름이 깨진 토막
        self.assertMix('Fabric\nNYLON 나일론 62% POLYESTER B2|O]AG] 25% WOOL & 10% CASHMERE 캐시미어 3%\nSize',
                       [group('', ('나일론', 62), ('폴리에스터', 25), ('울', 10), ('캐시미어', 3))], ocr=True)
        self.assertMix('Fabric\nCOTTON 2£ 100%\nSize', [group('', ('코튼', 100))], ocr=True)
        # ax-connection — 「(면)」이 「(4)」 「()」로 깨짐
        self.assertMix('FABRIC\n-COTTON (4) 100\nPRODUCT DETAILS', [group('', ('코튼', 100))], ocr=True)
        self.assertMix('FABRIC\nBODY\n-COTTON (#) 100\nLINING\n-POLYESTER (폴리에스터) 65\n-COTTON (면) 35\nPRODUCT DETAILS',
                       [group('겉감', ('코튼', 100)), group('안감', ('폴리에스터', 65), ('코튼', 35))], ocr=True)
        # 찌꺼기가 낀 부위는 합이 100 이 아니면 버린다 · 매장 글에서는 찌꺼기를 건너뛰지 않는다
        self.assertMix('Fabric\nNYLON 나일론 62% POLYESTER B2|O]AG] 25% WOOL & 10%\nSize', [], ocr=True)
        self.assertMix('Fabric COTTON 2£ 100% Size', [])


if __name__ == "__main__":
    unittest.main()
