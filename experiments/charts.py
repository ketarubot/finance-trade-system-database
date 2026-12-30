"""results/raw의 결과로 그래프를 그린다."""
import json
from .common import RAW, ROOT, med, quartiles
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
from matplotlib import font_manager as fm

# Pretendard가 설치되어 있으면 쓰고, 없으면 컨테이너에 든 나눔고딕을 쓴다
for f in fm.findSystemFonts():
    if any(n in f for n in ("Pretendard-Regular", "Pretendard-SemiBold", "NanumGothic")): fm.fontManager.addfont(f)
FONT = "Pretendard" if any(f.name == "Pretendard" for f in fm.fontManager.ttflist) else "NanumGothic"
BLUE, ORANGE, INK, MUTED, GRID, BG = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6", "#ffffff"
plt.rcParams.update({"font.family": FONT, "axes.unicode_minus": False, "figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG,
    "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": INK, "font.size": 11, "axes.titlesize": 12.5, "axes.titleweight": "semibold" if FONT == "Pretendard" else "bold", "axes.titlelocation": "left"})
load = lambda n: json.loads((RAW / f"{n}.json").read_text())
OUT = ROOT / "results/charts"


def bars(ax, labels, vals, fmt, title, xlabel, log=False, ranges=None):
    y = range(len(labels))
    if log:   # 로그 눈금에는 0이 없어 막대 길이를 비교할 수 없으므로 점으로 표시한다
        ax.plot(vals, y, "o", ms=9, color=BLUE)
    else:
        ax.barh(y, vals, height=.5, color=BLUE)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,g}"))
    ax.set_yticks(list(y), labels); ax.invert_yaxis(); ax.set_title(title, pad=12); ax.set_xlabel(xlabel)
    if ranges:   # 사분위 범위
        ax.hlines(list(y), [r[0] for r in ranges], [r[1] for r in ranges], color=INK, lw=1.6)
    for i, v in enumerate(vals):
        ax.annotate(fmt(v), (max(v, ranges[i][1]) if ranges else v, i), xytext=(10 if log else 6, 0), textcoords="offset points", va="center", fontsize=10.5)
    style(ax)
    if log:
        ax.set_xscale("log"); ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}")); ax.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter()); ax.set_xlim(.01, 300); ax.set_ylim(len(labels) - .5, -.5); ax.tick_params(which="both", length=0)
    else:
        ax.set_xlim(0, (max(vals) or 1) * 1.25)


def style(ax):
    for s in ("top", "right", "bottom"): ax.spines[s].set_visible(False)
    ax.spines["left"].set_color("#bdbdbd"); ax.tick_params(length=0); ax.grid(axis="x", color=GRID, lw=.8); ax.set_axisbelow(True)


def done(fig, name):
    OUT.mkdir(parents=True, exist_ok=True); fig.tight_layout(w_pad=3); fig.savefig(OUT / name, dpi=170); plt.close(fig); print("  그래프:", name)


def main():
    print("  글꼴:", FONT)
    s = load("01_index")["states"]; L = ["인덱스 없음", "단일", "복합", "커버링"]; K = ["none", "single", "composite", "covering"]
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
    for a, k, t in ((ax[0], "hot", "거래 집중 계좌 (10,000건)"), (ax[1], "normal", "일반 계좌 (36건)")):
        bars(a, L, [s[x][k]["median_ms"] for x in K], lambda v: f"{v:.2f}ms", t, "조회 시간 중앙값 (ms, 로그 눈금)", True)
    done(fig, "1_query_time.png")
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
    bars(ax[0], L, [s[x]["index_mb"] for x in K], lambda v: f"{v:.1f}MB", "추가 저장 공간", "인덱스 크기 (MB)")
    bars(ax[1], L, [s[x]["insert_median_ms"] for x in K], lambda v: f"{v:.0f}ms", "20,000건 INSERT 시간", "중앙값 (ms)")
    done(fig, "2_index_cost.png")

    d = load("03a_withdraw")["load"]; K = ["no_tx", "tx_plain", "for_update", "conditional"]
    fig, ax = plt.subplots(figsize=(9, 3.4))
    bars(ax, ["트랜잭션 없음", "트랜잭션 + 일반 SELECT", "SELECT ... FOR UPDATE", "조건부 UPDATE"], [med([r["money_created"] for r in d[k]]) for k in K],
         lambda v: f"{v:,.0f}원", "동시 출금 800건 뒤 잘못 늘어난 돈", "전체 잔액 차이 (원, 12회 중앙값)")
    done(fig, "3_lost_update.png")

    d = load("03b_deadlock")["load"]; K = list(d)
    N = {"unordered": "순서 없음", "unordered_retry": "순서 없음 + 재시도", "insert_first": "기록 먼저 저장", "ordered": "계좌 번호순",
         "ordered_work_inside": "번호순, 외부 작업 안", "ordered_work_outside": "번호순, 외부 작업 밖"}
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    bars(ax[0], [N[k] for k in K], [med([r["deadlocks"] for r in d[k]]) for k in K], lambda v: f"{v:,.0f}회", "데드락 발생 횟수", "이체 800건당 횟수 (12회 중앙값)")
    bars(ax[1], [N[k] for k in K], [med([r["tps"] for r in d[k]]) for k in K], lambda v: f"{v:,.0f}건", "초당 완료된 이체", "건/초 (막대: 12회 중앙값, 검은 선: 사분위 범위)",
         ranges=[quartiles([r["tps"] for r in d[k]]) for k in K])
    done(fig, "4_deadlock.png")

    d = load("04_batch")["strategies"]; K = list(d)
    fig, ax = plt.subplots(figsize=(9.5, 4))
    for j, (f, c, n) in enumerate((("missing", BLUE, "누락"), ("duplicated", ORANGE, "중복"))):
        ys = [i + (j - .5) * .32 for i in range(len(K))]; v = [d[k][f] for k in K]; ax.barh(ys, v, height=.28, color=c, label=n)
        for y, x in zip(ys, v): ax.annotate(f"{n} {x}건", (x, y), xytext=(6, 0), textcoords="offset points", va="center", fontsize=10)
    ax.set_yticks(range(len(K)), ["체크포인트 먼저 저장", "이체 먼저 저장, UNIQUE 없음", "이체 먼저 저장, UNIQUE 있음", "한 트랜잭션 + UNIQUE"])
    ax.invert_yaxis(); ax.set_xlim(0, 125); style(ax); ax.set_xlabel("이체 2,000건 중 건수"); ax.set_title("중단 후 재실행했을 때 누락·중복된 이체", pad=12)
    ax.legend(frameon=False, loc="lower right")
    done(fig, "5_batch.png")

    big, sm = load("01_index")["states"], load("01b_small_memory")["states"]; K = ["none", "single", "composite", "covering"]
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.9))
    for a, k, t in ((ax[0], "hot", "집중 계좌 1개를 반복 조회"), (ax[1], "normal", "일반 계좌 100개를 차례로 조회")):
        for src, c, n, dy in ((lambda s: big[s]["disk"][k], BLUE, "버퍼 풀 1GB", -.16), (lambda s: sm[s][k], ORANGE, "버퍼 풀 8MB", .16)):
            v = [src(s)["median_ms"] for s in K]; ys = [i + dy for i in range(4)]; a.plot(v, ys, "o", ms=8, color=c, label=n)
            for x, y in zip(v, ys): a.annotate(f"{x:.2f}ms", (x, y), xytext=(9, 0), textcoords="offset points", va="center", fontsize=9.5)
        a.set_yticks(range(4), ["인덱스 없음", "단일", "복합", "커버링"]); a.set_xscale("log"); a.set_xlim(.01, 400); a.set_ylim(3.5, -.5); style(a)
        a.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}")); a.xaxis.set_minor_formatter(matplotlib.ticker.NullFormatter()); a.tick_params(which="both", length=0)
        a.set_title(t, pad=12); a.set_xlabel("조회 시간 중앙값 (ms, 로그 눈금)")
    h, l = ax[0].get_legend_handles_labels(); fig.legend(h, l, frameon=False, loc="lower center", ncol=2, bbox_to_anchor=(.5, -.06))
    OUT.mkdir(parents=True, exist_ok=True); fig.tight_layout(w_pad=3); fig.savefig(OUT / "6_memory.png", dpi=170, bbox_inches="tight"); plt.close(fig); print("  그래프: 6_memory.png")

    d = load("06_failover")["trials"]; K = ["async_healthy", "async_cut", "semisync_healthy", "semisync_cut"]
    fig, ax = plt.subplots(figsize=(9.5, 3.6))
    bars(ax, ["비동기, 정상 복제 중", "비동기, 복제 수신 끊김", "반동기, 정상 복제 중", "반동기, 복제 수신 끊김"], [med([r["lost"] for r in d[k]]) for k in K],
         lambda v: f"{v:,.0f}건", "성공으로 응답했지만 서버 전환 뒤 사라진 이체", "건 (막대: 3회 중앙값, 검은 선: 최솟값~최댓값)", ranges=[(min(r["lost"] for r in d[k]), max(r["lost"] for r in d[k])) for k in K])
    done(fig, "7_failover.png")


if __name__ == "__main__":
    main()
