# -*- coding: utf-8 -*-
"""
黑猫投诉 API 拉取（独立执行，不写库、不发钉钉）

字段与 heimao_watche.resolve_dict / CatModels.to_json / 钉钉告警内容对齐，
并额外输出 API 原始扩展字段。

用法:
    python app/services/heimao_fetcher.py
    python app/services/heimao_fetcher.py --couid 5575971385 --page 1
    python app/services/heimao_fetcher.py --json
"""
import argparse
import hashlib
import json
import random
import time
import uuid

import requests

# 货拉拉APP 在黑猫投诉的企业 couid
DEFAULT_COUID = '5575971385'

DEFAULT_HEADER = {
    'user-agent': (
        'Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/65.0.3325.181 Safari/537.36'
    )
}

SIGN_SECRET = '$d6eb7ff91ee257475%'
API_URL = 'https://tousu.sina.com.cn/api/company/received_complaints'

# 与 cat_info 表 / to_json() 一致（入库 + 钉钉告警使用的字段）
DB_FIELD_ORDER = [
    'id', 'sn', 'source', 'keyword', 'url', 'title', 'content',
    'complaint_claim', 'complaint_obj', 'author', 'exist_date',
    'time_stamp', 'query_date', 'analy',
]

# API 返回、原项目未入库但一并输出的扩展字段
API_EXTRA_FIELD_ORDER = [
    'issue', 'status', 'display_date', 'couid', 'comment_id',
    'share_amount', 'comment_amount', 'upvote_amount', 'is_upvote',
    'author_avatar',
]

FIELD_LABELS = {
    'id': '记录ID',
    'sn': '投诉编号',
    'source': '来源',
    'keyword': '企业couid',
    'url': '详情链接',
    'title': '标题',
    'content': '投诉内容',
    'complaint_claim': '投诉诉求',
    'complaint_obj': '投诉对象',
    'author': '投诉人昵称',
    'exist_date': '投诉发布时间',
    'time_stamp': '投诉时间戳',
    'query_date': '本次抓取时间',
    'analy': '情感分析',
    'issue': '投诉问题',
    'status': '投诉状态码',
    'display_date': '展示日期',
    'couid': '企业couid(原始)',
    'comment_id': '评论ID',
    'share_amount': '分享数',
    'comment_amount': '评论数',
    'upvote_amount': '点赞数',
    'is_upvote': '是否已点赞',
    'author_avatar': '投诉人头像',
}


class HeimaoFetcher:
    """黑猫投诉企业投诉列表拉取器（字段对齐原项目入库/钉钉结构）。"""

    def __init__(self, couid=DEFAULT_COUID, page_size=10, headers=None):
        self.couid = str(couid)
        self.page_size = page_size
        self.headers = headers or DEFAULT_HEADER

    @staticmethod
    def _format_timestamp(time_stamp, fmt='%Y-%m-%d %H:%M:%S'):
        try:
            return time.strftime(fmt, time.localtime(int(time_stamp)))
        except (TypeError, ValueError, OSError):
            return time_stamp

    @staticmethod
    def _strip_highlight(text):
        if not text:
            return text
        return text.replace('<span class="code-red">', '').replace('</span>', '')

    def _build_signature(self, ts, rs, page):
        parts = sorted([
            ts, rs, SIGN_SECRET, self.couid, '1', str(self.page_size), str(page)
        ])
        return hashlib.sha256(''.join(parts).encode('utf-8')).hexdigest()

    def fetch_raw(self, page=1):
        """请求黑猫 API，返回原始 result 字段。"""
        ts = str(int(time.time() * 1000))
        rs = ''.join(
            random.choice(
                '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
            )
            for _ in range(16)
        )
        signature = self._build_signature(ts, rs, page)
        params = {
            'ts': ts,
            'rs': rs,
            'signature': signature,
            'type': 1,
            'page_size': self.page_size,
            'page': page,
            'couid': self.couid,
        }
        resp = requests.get(API_URL, params=params, headers=self.headers, timeout=15)
        resp.raise_for_status()
        payload = resp.json()
        return payload['result']

    def parse_complaint_item(self, item):
        """
        解析单条投诉，字段与 heimao_watche.resolve_dict / CatModels.to_json 一致，
        并附带 API 原始扩展字段。
        """
        main = item.get('main') or {}
        author = item.get('author') or {}

        title = self._strip_highlight(main.get('title'))
        cotitle = self._strip_highlight(main.get('cotitle'))
        content = main.get('summary')
        if not title or not content:
            return None

        created_at = int(main.get('created_at') or 0)
        query_date = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time()))

        # 对齐 resolve_dict / to_json（入库 + 钉钉 sendDingMsg 使用的结构）
        record = {
            'id': str(uuid.uuid1()),
            'sn': main.get('sn'),
            'source': '黑猫投诉',
            'keyword': self.couid,
            'url': str(main.get('url') or ''),
            'title': title,
            'content': content,
            'complaint_claim': main.get('appeal'),
            'complaint_obj': cotitle,
            'author': author.get('title'),
            'exist_date': self._format_timestamp(created_at),
            'time_stamp': created_at,
            'query_date': query_date,
            'analy': '负面',
            # API 扩展字段（原项目未入库，按“都输出”要求一并返回）
            'issue': main.get('issue'),
            'status': main.get('status'),
            'display_date': main.get('timestamp'),
            'couid': main.get('couid'),
            'comment_id': main.get('comment_id'),
            'share_amount': main.get('share_amount'),
            'comment_amount': main.get('comment_amount'),
            'upvote_amount': main.get('upvote_amount'),
            'is_upvote': main.get('is_upvote'),
            'author_avatar': author.get('avatar'),
        }
        return record

    def parse_complaints(self, result):
        """将 API result 解析为完整字段 dict 列表。"""
        complaints = result.get('data', {}).get('complaints') or []
        parsed = []
        for item in complaints:
            record = self.parse_complaint_item(item)
            if record:
                parsed.append(record)
        return parsed

    def fetch(self, page=1):
        """拉取并解析一页投诉，返回完整字段 dict 列表。"""
        result = self.fetch_raw(page=page)
        status = result.get('status') or {}
        if status.get('code') != 0:
            raise RuntimeError(f"黑猫 API 异常: {status}")
        return self.parse_complaints(result)

    @staticmethod
    def ordered_record(record):
        """按固定字段顺序输出，便于阅读和对比。"""
        ordered = {}
        for key in DB_FIELD_ORDER + API_EXTRA_FIELD_ORDER:
            if key in record:
                ordered[key] = record[key]
        for key, value in record.items():
            if key not in ordered:
                ordered[key] = value
        return ordered

    @staticmethod
    def format_record_text(record):
        """格式化为可读文本（输出全部字段）。"""
        lines = []
        ordered = HeimaoFetcher.ordered_record(record)
        for key, value in ordered.items():
            label = FIELD_LABELS.get(key, key)
            lines.append(f'{label}({key}): {value}')
        return '\n'.join(lines)

    def print_complaints(self, page=1, limit=None):
        """拉取并打印全部字段。"""
        result = self.fetch_raw(page=page)
        status = result.get('status') or {}
        complaints = self.parse_complaints(result)

        print(f"API 状态: {status}")
        print(f"企业 couid: {self.couid}")
        print(f"拉取条数: {len(complaints)}\n")

        show = complaints if limit is None else complaints[:limit]
        for i, item in enumerate(show, 1):
            print(f"{'=' * 60}")
            print(f"第 {i} 条")
            print(f"{'=' * 60}")
            print(self.format_record_text(item))
            print()

        return complaints


def main():
    parser = argparse.ArgumentParser(description='黑猫投诉 API 试拉（全字段输出，不写库）')
    parser.add_argument(
        '--couid', default=DEFAULT_COUID,
        help=f'企业 couid，默认货拉拉 {DEFAULT_COUID}'
    )
    parser.add_argument('--page', type=int, default=1, help='页码，默认 1')
    parser.add_argument(
        '--limit', type=int, default=0,
        help='打印条数，0 表示本页全部，默认 0'
    )
    parser.add_argument('--json', action='store_true', help='以 JSON 输出全部字段')
    args = parser.parse_args()

    fetcher = HeimaoFetcher(couid=args.couid)
    limit = None if args.limit == 0 else args.limit

    if args.json:
        complaints = fetcher.fetch(page=args.page)
        show = complaints if limit is None else complaints[:limit]
        output = [HeimaoFetcher.ordered_record(item) for item in show]
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        fetcher.print_complaints(page=args.page, limit=limit)


if __name__ == '__main__':
    main()
