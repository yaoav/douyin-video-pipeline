#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""话题聚类：TF-IDF + KMeans，输出每簇关键词与代表视频。

用法:
  python3 scripts/cluster.py --k 10
输入: data/text/*.txt + data/taxonomy.json
输出: data/clusters.json
"""
import argparse
import collections
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from common import DATA, TEXT  # noqa: E402

import jieba  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.metrics.pairwise import cosine_similarity  # noqa: E402

STOP = set("""
的 了 是 在 我 你 他 她 它 我们 你们 他们 这 那 这个 那个 这样 那样 就 也 都 还 又 很 太 更 最
和 与 跟 把 被 让 给 对 从 到 于 为 以 及 或 而 但 但是 所以 因为 如果 那么 什么 怎么 为什么
一个 一些 一种 一样 一点 一下 一直 一定 一般 可以 可能 应该 需要 就是 不是 没有 知道 觉得
对吧 对不对 是不是 好好 然后 现在 时候 东西 问题 事情 大家 自己 别人 这里 那里 上面 下面
啊 吧 呢 吗 嘛 哦 嗯 呀 哈 啦 呗 的话 这个 那个 这些 那些 其实 真的 非常 特别 比较
""".split())

JUNK = re.compile(r"[^\u4e00-\u9fa5A-Za-z0-9]+")


def clean(t):
    return JUNK.sub(" ", t)


def tokenize(t):
    return [w for w in jieba.cut(clean(t)) if len(w) > 1 and w not in STOP and not w.isdigit()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(TEXT))
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--tax", default=str(DATA / "taxonomy.json"))
    ap.add_argument("--out", default=str(DATA / "clusters.json"))
    a = ap.parse_args()

    files = sorted(pathlib.Path(a.dir).glob("*.txt"))
    docs, ids = [], []
    for p in files:
        t = p.read_text(errors="ignore")
        if len(t) < 200:
            continue
        docs.append(" ".join(tokenize(t)))
        ids.append(p.stem)
    print(f"docs={len(docs)}")
    if len(docs) < 8:
        raise SystemExit("有效文本不足 8 条，跳过聚类")

    vec = TfidfVectorizer(token_pattern=r"(?u)\S+", max_df=0.6, min_df=3)
    X = vec.fit_transform(docs)
    k = min(a.k, max(2, len(docs) // 8))
    km = KMeans(n_clusters=k, n_init=10, random_state=42).fit(X)
    terms = np.array(vec.get_feature_names_out())

    tax = {}
    if pathlib.Path(a.tax).exists():
        tax = {r["id"]: r for r in json.loads(pathlib.Path(a.tax).read_text())}

    out = []
    for ci in range(k):
        idx = np.where(km.labels_ == ci)[0]
        centroid = km.cluster_centers_[ci]
        top = terms[np.argsort(centroid)[::-1][:14]].tolist()
        sub = X[idx]
        sims = cosine_similarity(sub, centroid.reshape(1, -1)).ravel()
        order = idx[np.argsort(sims)[::-1][:5]]
        reps = [{"id": ids[i], "title": (tax.get(ids[i], {}).get("title") or "")[:40],
                 "rule": tax.get(ids[i], {}).get("rule"), "sec": tax.get(ids[i], {}).get("sec")}
                for i in order]
        comp = collections.Counter(tax.get(ids[i], {}).get("rule", "?") for i in idx)
        out.append({"cluster": ci, "size": int(len(idx)), "keywords": top,
                    "rule_mix": dict(comp), "reps": reps})
    out.sort(key=lambda x: -x["size"])
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1))

    for c in out:
        print(f"\n#{c['cluster']} n={c['size']} {c['rule_mix']}")
        print("  kw:", " ".join(c["keywords"][:10]))
        for r in c["reps"][:2]:
            print(f"   - {r['rule']} {r['sec']}s {r['title']}")


if __name__ == "__main__":
    main()
