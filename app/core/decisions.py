"""2026-12 复检。只匹配已核对的来源、标题、答案三元组，不依赖用户库行号。"""

BAD_SNAPSHOT = ("https://wiki.mysqil.com/", "d41e371264ccd1eb9f1e2206c3122a5fb1140c57")

BAD_DERIVATIVES = {
    "a84e202b6e01ecac53d8fafa94886bdddecc2d928d937ea49a8a07aef5d2a5dc",  # 雾中朔望星回活动时间
    "161bf0dba69f97e96d87ecf1b39d9cdf1c691e5947cf085ac332e072e991c393",  # 残虹与娇娜莉卡池时间
    "928bbb03e88e33b1a28ecb9f8ff3084cd980ae229b151d4c52edbd94b3756e9e",  # 灵可与冯卡池时间
    "c74d55b0e53a177eebfbd8241e7c1e75bf471ec74e95d81dc879b9a2658e31e3",  # 登录签到与同期活动
}

VIDEO_HEADLINES = {
    "aeb824a03fd2fcbac3cf51aa379189edc844266b26a061f34a4ff248aacf7364",  # 异环1.3版本主线更新
    "5188fd42831f43a91e817c6348ff6287e2a3473c719179e33e83d4b3cad651d9",  # 异环1.1版本主线名称
    "0c2d48f70de23e752a014bfc5d62346643b34797b28a61f6ffc4035d1f92399d",  # 异环1.3版本剧情名称
    "17d1b456e8e306e27559e45292ceff7b926f96d8d5cea9004456daefd24deef6",  # 异环公测1.0五大区域
    "0bd87254d90daccbd986e1ac201992ea5cb8be1f5beec91388b9933f3736879c",  # 战斗机制与配队讲解视频
    "a4535491e5beaa64e28c78f6a6dc1f520538e054d9eb0a4e5404b00beae243a7",  # 常驻S自选解析视频
    "c56e903b3506209cc9b448df81adbe425e4d1a120f102a9e5452d3e233a6a16e",  # 开服限定娜娜莉抽卡推荐
    "e27f0587244819260b248462e7d45a8188038e4b0fd27281ee45c8d1b30cc63c",  # 1.4前瞻定档9.16
    "06bfadcfa80ab805b4d27a9cb49348fe3631dcde5a8c17a5d7563bfa53c4ad44",  # 1.4优化与新增系统
}

HOLD_DATE = {
    "609dbe9bc911f809e03ad24fe7df3d320473eada672a88fa8d021b21d0bb481e",  # 异环版本更新时间线
    "3383d1dcfc7a2ea86e099cc003599146253142b29206b8cfa1b448c5d22813d8",  # 活动时间
}

SUPERSEDED = {
    # 《异环》游戏类型
    "a5ebeff15a7829d6d2aa5e82ca707c205af9fe60fd414207fda35b9696965ae7":
        "54f0a60c7332545bc8b42fddab4a2420cb4214c8b29c7d74886edb03bc1d27c4",
    # 异环游戏基本介绍
    "1bc1ac8a302591ae6557a41832105429af174f42426d8a700ab823f05f47c237":
        "22d14f4c8fc6cc5a98eff220c371e0898a7af7d1c2d1ae788207cda92074f5ce",
}
