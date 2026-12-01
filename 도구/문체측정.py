"""문체측정 — 한국어 글의 문체 수치를 잰다 (기획.md 5.5).

사용:
    python 문체측정.py 글.md [글2.md ...]          # 사람이 읽는 요약
    python 문체측정.py --json 글.md                # JSON
    python 문체측정.py --brief 글.md               # 핵심 지표 한 줄

규칙
- 대사: 따옴표(“” "" ‘’ '' 「」 『』) 안. 서술문 지표는 대사를 뺀 글로 잰다.
- 어절: 공백으로 나눈 덩어리. 비율은 '어절 100개당'.
- 부사: kiwipiepy 품사 MAG(일반 부사)·MAJ(접속 부사). MAG는 정도·강조양태·의성의태·그 밖으로 나눈다.
  분류 목록은 아래 상수. '-게' 꼴(빠르게)은 부사로 세지 않고 따로 센다(부사를 숨겼는지 감시).
- 용건까지 거리·필수 요소 누락은 뜻을 읽어야 하므로 이 도구가 재지 않는다(심판이 잰다).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

from kiwipiepy import Kiwi

# --- 부사 분류 목록 (0-1회차 첫 판. 걸러지지 않은 것은 '그 밖'으로 간다) ---
정도부사 = set("""매우 너무 아주 정말 진짜 무척 몹시 굉장히 엄청 대단히 상당히 꽤 퍽 참 되게 가장 제일 훨씬 더욱 더 덜 조금 약간 다소
극히 지극히 아주아주 너무나 너무도 정말로 참으로 무지 완전히 전혀 거의 별로 그다지 꽤나 한층 더더욱 한결 사뭇 자못 너무너무""".split())
강조양태부사 = set("""갑자기 문득 결국 마침내 드디어 그저 다만 단지 오직 오로지 그냥 분명히 확실히 물론 당연히 역시 과연 아마 어쩌면 혹시 설마
도대체 대체 비로소 이미 벌써 겨우 고작 차마 도저히 절대 절대로 반드시 꼭 결코 아무래도 어차피 하필 마치 정녕 정작 괜히 차라리 기어이 기어코
여전히 그만 슬며시 슬그머니 불쑥 문득문득 별안간 홀연 어느새 마냥 비단 실로 사실 이내 곧 금세 금방 이윽고 막 방금 가만히""".split())
# 의성어·의태어: 반복형(주룩주룩, 반짝반짝, 두근두근, 터벅터벅)은 규칙으로 잡고, 반복이 아닌 것은 목록으로 잡는다.
의성의태목록 = set("""살짝 슬쩍 꾹 꽉 툭 탁 쾅 쿵 펑 휙 획 훅 확 쏙 쑥 뚝 똑 딱 퍽 벌떡 털썩 풀썩 덥석 와락 왈칵 울컥 움찔 흠칫 멈칫 주춤 질끈
번쩍 반짝 깜짝 화들짝 후다닥 허둥지둥 우르르 와르르 데굴데굴 졸졸 콸콸 쨍그랑 덜컥 덜컹 철썩 찰싹 사르르 스르르 살금살금
피식 씩 싱긋 빙긋 방긋 생긋 히죽 킥 흘깃 힐끗 힐끔 물끄러미 멍하니 빤히 뚫어지게 우두커니 오도카니""".split())
강조양태부사 |= {"끝내", "끝끝내", "애초에", "결국에"}
부정부사 = {"안", "못"}  # 문법적 부정. 줄일 대상이 아니므로 '전체'에서 뺀다
# 형태소 분석기가 명사(NNG)로 가르는 부사. 뒤에 조사·서술격 조사가 붙지 않으면 부사로 센다.
명사꼴부사 = {"결국", "사실", "정말", "진짜", "당연", "잠시", "잠깐", "순간", "평생", "한때", "요즘", "오늘", "어제", "내일"}
명사꼴부사_셀것 = {"결국", "사실", "정말", "진짜", "잠시", "잠깐"}
접속부사_보강 = set("그리고 그러나 하지만 그런데 그래서 그러므로 따라서 또한 또 게다가 더구나 즉 곧 한편 반면 그러면 그럼 그래도 그렇지만 그러니까 왜냐하면 및 혹은 또는".split())

# --- 문장 패턴 (정규식, 원문 대상) ---
번역투_패턴 = {
    "~에 의해": r"에\s?의해|에\s?의하여|에\s?의한",
    "~에 대해/대한": r"에\s?대해|에\s?대하여|에\s?대한",
    "~을 통해": r"[을를]\s?통해|[을를]\s?통하여|[을를]\s?통한",
    "~에 있어서": r"에\s?있어서|에\s?있어",
    "~로부터": r"로부터|으로부터",
    "~을 가지다(have)": r"[을를]\s?가지고\s?있|[을를]\s?가진다|[을를]\s?가졌다|[을를]\s?갖고\s?있",
    "~에 다름 아니다": r"에\s?다름\s?아니",
    "~하는 중이다": r"[는은]\s?중이다|[는은]\s?중이었다",
    "~임에 틀림없다": r"[임음]에\s?틀림없",
}
이중피동_패턴 = r"(되어|보여|쓰여|불려|읽혀|잊혀|열려|닫혀|믿겨|놓여|쌓여|씌여|나뉘어|모여|이뤄|이루어)(지|진|져|졌|질|짐)"
AI티_패턴 = {
    "마치 ~처럼/듯": r"마치\s",
    "~가 아니라 ~였다/이다": r"[이가]\s?아니라[^.?!\n]{1,40}(였다|이었다|였던|이다|다\.)",
    "~하도록 하겠습니다": r"하도록\s?하겠습니다",
    "~드리고자 합니다": r"드리고자\s?합니다|드리고자\s?하오니",
    "감정 낱말 직접 진술": r"(슬펐다|기뻤다|외로웠다|먹먹했다|벅찼다|아팠다|행복했다|두려웠다|서글펐다|뭉클했다|울컥했다)",
}
# 지켜보기 지표(0-1회차 기준선에서 찾은 '모범생 버릇', 보정/AI티_목록_초안.md). 감점하지 않고 빈도만 본다.
지켜보기_패턴 = {
    "A1 '아니라'": r"아니라",
    "A2 '것이다.' 종결": r"것이다\.",
    "A4 셋 나열": r"[^,\n.]{1,20}, [^,\n.]{1,20}, [^,\n.]{1,25}",
    "A8 '결론부터'": r"결론부터",
}
QUOTE_RE = re.compile(r"“[^”]*”|\"[^\"\n]*\"|‘[^’]*’|'[^'\n]*'|「[^」]*」|『[^』]*』")

kiwi = Kiwi()


def 반복형(form: str) -> bool:
    n = len(form)
    return n >= 4 and n % 2 == 0 and form[: n // 2] == form[n // 2:]


def 부사_분류(form: str, tag: str) -> str:
    if tag == "MAJ" or form in 접속부사_보강:
        return "접속"
    if form in 부정부사:
        return "부정"
    if form in 정도부사:
        return "정도"
    if form in 강조양태부사:
        return "강조양태"
    if 반복형(form) or form in 의성의태목록:
        return "의성의태"
    return "그밖"


def per100(n: int, base: int) -> float:
    return round(n * 100 / base, 2) if base else 0.0


def 재기(text: str) -> dict:
    text = text.replace("\r\n", "\n")
    대사들 = QUOTE_RE.findall(text)
    대사글자 = sum(len(q) for q in 대사들)
    서술문 = QUOTE_RE.sub(" ", text)
    전체글자 = len(re.sub(r"\s", "", text))

    문단들 = [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    문단_문장수 = [len(kiwi.split_into_sents(p)) for p in 문단들]
    문단_글자수 = [len(re.sub(r"\s", "", p)) for p in 문단들]

    # 서술문 기준 문장
    sents = [s for p in 서술문.split("\n") if p.strip() for s in kiwi.split_into_sents(p) if s.text.strip()]
    어절수 = len(서술문.split())
    문장길이 = [len(s.text.split()) for s in sents if s.text.strip(" .?!…\"'")]

    부사 = {"정도": [], "강조양태": [], "의성의태": [], "그밖": [], "접속": [], "부정": []}
    게꼴 = 관형형 = 의 = 것 = 수있다 = 적 = 들 = 0
    끝맺음 = []
    접속시작 = 0
    for s in sents:
        toks = kiwi.tokenize(s.text)
        if not toks:
            continue
        if toks[0].tag == "MAJ" or toks[0].form in 접속부사_보강:
            접속시작 += 1
        for i, t in enumerate(toks):
            if t.tag in ("MAG", "MAJ"):
                부사[부사_분류(t.form, t.tag)].append(t.form)
            elif (t.tag == "NNG" and t.form in 명사꼴부사_셀것
                  and not (i + 1 < len(toks) and (toks[i + 1].tag.startswith("J") or toks[i + 1].tag == "VCP"))
                  and not (i and toks[i - 1].tag in ("MM", "IC", "NP", "ETM"))):
                부사[부사_분류(t.form, "MAG")].append(t.form)
            elif t.tag == "EC" and t.form == "게" and i and toks[i - 1].tag.startswith("VA"):
                게꼴 += 1
            elif t.tag == "ETM":
                관형형 += 1
            elif t.tag == "JKG":
                의 += 1
            elif t.tag == "NNB" and t.form in ("것", "거"):
                것 += 1
            elif t.tag == "XSN" and t.form == "적":
                적 += 1
            elif t.tag == "XSN" and t.form == "들":
                들 += 1
            if t.tag == "NNB" and t.form == "수" and i + 1 < len(toks) and toks[i + 1].form in ("있", "없"):
                수있다 += 1
        # 끝맺음: 마지막 EF와 그 앞 EP
        efs = [i for i, t in enumerate(toks) if t.tag == "EF"]
        if efs:
            j = efs[-1]
            ep = toks[j - 1].form if j and toks[j - 1].tag == "EP" else ""
            끝맺음.append(("었" if ep in ("었", "았", "였", "ㅆ") else ep) + "+" + toks[j].form)
        else:
            끝맺음.append("(없음)")

    # 같은 끝맺음 최장 연속
    최장, 현재 = 0, 0
    for a, b in zip([None] + 끝맺음, 끝맺음):
        현재 = 현재 + 1 if a == b else 1
        최장 = max(최장, 현재)
    었다 = sum(1 for e in 끝맺음 if e == "었+다")

    # '의' 연쇄: 한 어절 건너 안쪽에 '의'가 두 번(예: 우리의 삶의 의미)
    의연쇄 = len(re.findall(r"\S+의\s+(?:\S+\s+)?\S+의\s", 서술문))

    부사합 = sum(len(v) for k, v in 부사.items() if k != "부정")
    결과 = {
        "글자수(공백 제외)": 전체글자,
        "서술문 어절수": 어절수,
        "문장수(서술문)": len(sents),
        "문단수": len(문단들),
        "대사 비율(%)": round(대사글자 * 100 / max(1, len(text)), 1),
        "부사율(어절100당, 서술문)": {
            "전체": per100(부사합, 어절수),
            "정도": per100(len(부사["정도"]), 어절수),
            "강조양태": per100(len(부사["강조양태"]), 어절수),
            "의성의태": per100(len(부사["의성의태"]), 어절수),
            "그밖": per100(len(부사["그밖"]), 어절수),
            "접속": per100(len(부사["접속"]), 어절수),
            "부정(전체에서 뺌)": per100(len(부사["부정"]), 어절수),
        },
        "부사 목록": {k: v for k, v in 부사.items()},
        "꾸밈말 감시(어절100당)": {"-게 꼴": per100(게꼴, 어절수), "관형형 어미": per100(관형형, 어절수)},
        "문장 길이(어절)": {
            "평균": round(statistics.mean(문장길이), 1) if 문장길이 else 0,
            "표준편차": round(statistics.pstdev(문장길이), 1) if 문장길이 else 0,
            "최장": max(문장길이) if 문장길이 else 0,
            "짧은 문장(4어절 이하) %": round(sum(1 for x in 문장길이 if x <= 4) * 100 / len(문장길이), 1) if 문장길이 else 0,
            "긴 문장(15어절 이상) %": round(sum(1 for x in 문장길이 if x >= 15) * 100 / len(문장길이), 1) if 문장길이 else 0,
        },
        "끝맺음": {
            "'-었다' 비율(%)": round(었다 * 100 / max(1, len(끝맺음)), 1),
            "같은 끝맺음 최장 연속": 최장,
        },
        "군더더기(어절100당)": {
            "의": per100(의, 어절수), "것": per100(것, 어절수), "수 있다/없다": per100(수있다, 어절수),
            "-적": per100(적, 어절수), "-들": per100(들, 어절수),
        },
        "'의' 연쇄(건)": 의연쇄,
        "번역투(건)": {k: len(re.findall(p, text)) for k, p in 번역투_패턴.items() if re.findall(p, text)},
        "이중 피동(건)": [m.group(0) for m in re.finditer(이중피동_패턴, text)],
        "접속부사로 여는 문장(%)": round(접속시작 * 100 / max(1, len(sents)), 1),
        "문단 길이": {
            "문장수 평균": round(statistics.mean(문단_문장수), 1) if 문단_문장수 else 0,
            "글자수 평균": round(statistics.mean(문단_글자수), 1) if 문단_글자수 else 0,
            "글자수 표준편차": round(statistics.pstdev(문단_글자수), 1) if 문단_글자수 else 0,
        },
        "AI티(건)": {k: len(re.findall(p, text)) for k, p in AI티_패턴.items() if re.findall(p, text)},
        "지켜보기(1000자당)": {k: round(len(re.findall(p, text)) * 1000 / max(1, len(text)), 2)
                          for k, p in 지켜보기_패턴.items()},
    }
    return 결과


def 한줄(이름: str, r: dict) -> str:
    a = r["부사율(어절100당, 서술문)"]
    었다 = r["끝맺음"]["'-었다' 비율(%)"]
    번역투 = sum(r["번역투(건)"].values())
    ai = sum(r["AI티(건)"].values())
    return (f"{이름}: {r['글자수(공백 제외)']}자 | 부사 {a['전체']} (정도 {a['정도']}·강조 {a['강조양태']}·의태 {a['의성의태']}·접속 {a['접속']}) "
            f"| 문장 {r['문장 길이(어절)']['평균']}어절(짧은 {r['문장 길이(어절)']['짧은 문장(4어절 이하) %']}%·긴 {r['문장 길이(어절)']['긴 문장(15어절 이상) %']}%) "
            f"| '-었다' {었다}%(최장 연속 {r['끝맺음']['같은 끝맺음 최장 연속']}) | 번역투 {번역투} "
            f"| 이중피동 {len(r['이중 피동(건)'])} | AI티 {ai} | 대사 {r['대사 비율(%)']}% "
            f"| 지켜보기(1000자당) " + " ".join(f"{k.split()[0]} {v}" for k, v in r["지켜보기(1000자당)"].items()))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true")
    args = ap.parse_args()
    out = {}
    for f in args.files:
        p = Path(f)
        이름 = p.name if [Path(x).name for x in args.files].count(p.name) == 1 else p.as_posix()
        out[이름] = 재기(p.read_text(encoding="utf-8"))
    if args.json:
        json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
        print()
    elif args.brief:
        for k, v in out.items():
            print(한줄(k, v))
    else:
        for k, v in out.items():
            print(f"== {k}")
            for kk, vv in v.items():
                print(f"  {kk}: {vv}")


if __name__ == "__main__":
    main()
