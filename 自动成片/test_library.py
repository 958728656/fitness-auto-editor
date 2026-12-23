"""动作匹配、剪辑时间线和阶段方向。可在自动成片目录执行 python -m unittest test_library。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from captions import dress, find_profiles, infer
from media import Clip
from motion import JOINTS, SPAN, STAGES, estimate, phases
from sequence import SHORT, poster_frame
from smartcut import chapters, plan
from studio import CFG, FPS, SPF, section


class LibraryTests(unittest.TestCase):
    def test_priority_over_similar_profiles(self):
        from captions import matches

        for n, row in enumerate(CFG["动作"], 1):
            for name in ["".join(row["标题"]), *row.get("别名", [])]:
                with self.subTest(name=name):
                    self.assertEqual(matches(name), {(n, "")})

    def test_similar_profiles(self):
        for name, expected in (
            ("上斜史密斯卧推", 16), ("弹力带划船", 35), ("单臂俯身开肘哑铃划船", 105),
            ("坐姿弹力带开肘划船", 104), ("半跪姿单臂高位下拉", 31), ("直臂绳索下压", 34),
            ("反手弹力带高位下拉", 33), ("跪姿俯卧撑", 26), ("单臂哑铃弯举", 54),
            ("单腿硬拉", 81), ("单腿臀桥", 84), ("哑铃侧平举", 8), ("负重侧平板支撑", 96),
        ):
            with self.subTest(name=name):
                self.assertEqual(infer("03_" + name, [], 100), [(0, 100, expected, name)])
                self.assertEqual(infer("素材", [(0, 80, "接下来做" + name)], 100),
                                 [(0, 100, expected, name)])
        for stem, spoken in (("背部训练", ""), ("素材", "不要做弹力带划船"),
                             ("单腿臀桥", "上斜史密斯卧推"), ("素材", "弹力带划船和单腿臀桥"),
                             ("仰卧哑铃过顶推", ""), ("坐姿颈后臂屈伸", "")):
            with self.subTest(stem=stem, spoken=spoken):
                self.assertEqual(infer(stem, [(0, 75, spoken)], 90)[0][2], 0)

    def test_similar_profile_titles_and_chapters(self):
        from finish import PaperFilm
        from studio import layout

        lines = [(0, 55, "弹力带划船"), (90, 150, "弹力绳划船"), (180, 240, "反手高位下拉")]
        self.assertEqual(chapters("合集", lines, 270),
                         [(0, 90, 35, "弹力带划船"), (90, 180, 35, "弹力绳划船"), (180, 270, 33, "")])
        clip = SimpleNamespace(movie=Path("合集.mp4"), n=90, warnings=[])
        dress(clip, 35, [], reference_name="弹力带划船")
        self.assertEqual("".join(clip.title), "弹力带划船")
        self.assertIn("坐姿绳索划船", clip.warnings[0])
        with patch.object(layout, "txt", wraps=layout.txt) as draw:
            PaperFilm.plate(clip, 0, "")
        self.assertTrue(any("相近" in call.args[3] for call in draw.call_args_list))

    def test_names(self):
        for n, row in enumerate(CFG["动作"], 1):
            self.assertIn(n, SHORT)
            self.assertIn(row["部位"], ("胸", "背", "肩", "手臂", "臀腿", "核心"))
            self.assertIn(STAGES[n], {*JOINTS, *SPAN, "耸肩", "转体", "侧屈", "保持", None})
            for name in ["".join(row["标题"]), *row.get("别名", [])]:
                with self.subTest(n=n, name=name):
                    self.assertEqual(find_profiles("01_" + name), {n})

    def test_camera_directions(self):
        library = CFG["动作"]
        for row in library:
            self.assertIn(row["机位"], {"正面", "正侧面", "正后方"})
        for n, direction in {1: "正后方", 6: "正侧面", 10: "正面", 14: "正面",
                             33: "正后方", 73: "正侧面", 89: "正后方", 96: "正侧面",
                             105: "正后方", 117: "正侧面"}.items():
            self.assertEqual(library[n-1]["机位"], direction)

    def test_regions(self):
        regions = CFG["解剖分区"]
        for n, row in enumerate(CFG["动作"], 1):
            with self.subTest(n=n):
                main, support = [
                    {mesh for name in row[key] for mesh in regions[name]}
                    for key in ("重点分区", "协同分区")
                ]
                self.assertTrue(main)
                self.assertFalse(main & support)
                self.assertEqual(bool(support), bool(row.get("协同")))
                self.assertIn(row["标示侧"], ("双", "左", "右"))
                self.assertTrue(0 < len(row["训练区域"].strip()) <= 5)
        self.assertNotIn("biceps_femoris_short", regions["腘绳肌伸髋部"])
        self.assertIn("biceps_femoris_short", regions["腘绳肌"])

    def test_region_agrees_with_highlight(self):
        expected = {
            "肩前侧": ["三角肌前束"],
            "肩外侧": ["三角肌中束"],
            "肩后侧": ["三角肌后束"],
            "肩前外侧": ["三角肌前束", "三角肌中束"],
            "肩后外侧": ["三角肌中束", "三角肌后束"],
            "上胸": ["胸大肌锁骨部"],
            "中下胸": ["胸大肌中下部"],
            "胸部": ["胸大肌"],
            "上臂及前臂": ["肱桡肌", "肱肌"],
            "腹部": ["腹直肌"],
            "侧腹": ["腹外斜肌"],
            "臀外侧": ["臀中肌"],
            "髋前侧": ["髂腰肌"],
        }
        by_part = {frozenset(parts): region for region, parts in expected.items()}
        for n, row in enumerate(CFG["动作"], 1):
            parts = frozenset(row["重点分区"])
            region = row["训练区域"]
            with self.subTest(n=n):
                if parts in by_part or region in expected:
                    self.assertEqual(region, by_part.get(parts))
                for key in ("重点分区", "协同分区"):
                    self.assertEqual(len(row[key]), len(set(row[key])))
                self.assertIn(row["标示侧"], {"左", "右", "双"})

    def test_anatomical_location_and_working_side(self):
        groups = CFG["解剖分区"]
        for name, base in (
            ("三角肌前束", "deltoid_anterior"), ("三角肌中束", "deltoid_lateral"),
            ("三角肌后束", "deltoid_posterior"), ("斜方肌中束", "trapezius_middle"),
            ("菱形肌", "rhomboids"), ("前锯肌", "serratus_anterior"),
            ("背阔肌", "latissimus_dorsi"), ("竖脊肌", "erector_spinae"),
            ("臀中肌", "gluteus_medius"), ("腹外斜肌", "external_oblique"),
        ):
            self.assertEqual(groups[name], [base])
        self.assertEqual(groups["胸大肌锁骨部"], ["pectoralis_major_clavicular"])
        self.assertEqual(set(groups["胸大肌中下部"]),
                         {"pectoralis_major_sternocostal", "pectoralis_major_abdominal"})
        rows = dict(enumerate(CFG["动作"], 1))
        for n, name in ((12, "三角肌中束"), (25, "胸大肌中下部"), (46, "三角肌前束"),
                        (109, "腹外斜肌"), (117, "臀中肌"), (118, "腘绳肌")):
            self.assertEqual(rows[n]["重点分区"], [name])
        for n in (37, 59, 65, 73, 74, 75, 87, 109, 117, 118):
            self.assertEqual(rows[n]["标示侧"], "左")
        self.assertEqual(rows[96]["标示侧"], "右")
        for n in (41, 80, 81, 82, 89, 93, 94, 104, 105):
            self.assertTrue(rows[n]["深层示意"])
        for n in (5, 7, 42, 43, 44, 45, 108):
            self.assertEqual(set(rows[n]["重点分区"]), {"三角肌前束", "三角肌中束"})

    def test_highlight_roles(self):
        rows = dict(enumerate(CFG["动作"], 1))
        for n in (14, 15, 19):
            self.assertEqual(rows[n]["标示侧"], "双")
            self.assertEqual(rows[n]["重点分区"], ["胸大肌"])
            self.assertEqual(set(rows[n]["协同分区"]), {"肱三头肌", "三角肌前束"})
        self.assertEqual(rows[66]["重点分区"], ["肱三头肌"])
        self.assertEqual(rows[88]["重点分区"], ["腓肠肌"])
        self.assertEqual(rows[89]["重点分区"], ["比目鱼肌"])
        self.assertTrue(rows[89]["深层示意"])
        for n in (93, 94):
            self.assertEqual(rows[n]["重点分区"], ["髂腰肌"])
            self.assertEqual(set(rows[n]["协同分区"]), {"腹直肌", "腹外斜肌", "股直肌"})
        self.assertEqual(rows[96]["标示侧"], "右")
        self.assertEqual(rows[96]["重点分区"], ["腹外斜肌"])

    def test_support_and_stability(self):
        groups = CFG["解剖分区"]
        rows = dict(enumerate(CFG["动作"], 1))
        for n, row in rows.items():
            with self.subTest(n=n):
                # 分区按模型名字校验，避免把同一块肌肉同时列为高亮和补充。
                names = [name for role in ("重点分区", "协同分区", "补充协同", "稳定分区")
                         for name in row.get(role, [])]
                meshes = [part for name in names for part in groups[name]]
                self.assertEqual(len(meshes), len(set(meshes)))
                expected = "、".join(row["协同分区"]).replace("腘绳肌伸髋部", "腘绳肌")
                self.assertEqual(row.get("协同", ""), expected)
        for n in (*range(28, 34), *range(35, 41), 104, 105, 114):
            with self.subTest(n=n):
                row = rows[n]
                visible = set(row["重点分区"] + row["协同分区"])
                self.assertTrue({"斜方肌中束", "斜方肌下束", "菱形肌", "背阔肌",
                                 "三角肌后束", "肱二头肌", "肱肌", "肱桡肌"} <= visible)
                self.assertTrue(row["深层示意"])
                if n <= 33:
                    self.assertEqual(row["重点分区"], ["背阔肌"])
                    self.assertIn("大圆肌", row["协同分区"])
        self.assertEqual(rows[33]["简称"], "反手高位下拉")
        self.assertIn("肱三头肌长头", rows[34]["协同分区"])
        self.assertFalse(set(rows[34]["协同分区"]) & {"肱二头肌", "肱肌", "肱桡肌"})
        for n in (16, 17, 22):
            self.assertIn("胸大肌中下部", rows[n]["协同分区"])
        for n in (18, 25, 27):
            self.assertIn("胸大肌锁骨部", rows[n]["协同分区"])
        for n in (7, 26, 42, 43, 44, 45, 107, 108):
            self.assertIn("前锯肌", rows[n]["协同分区"])
        for n in (61, 62, 63, 64, 65, 116):
            self.assertIn("肘肌", rows[n]["协同分区"])
        for n in (73, 74, 75):
            self.assertIn("臀中肌", rows[n]["协同分区"])
        for n in (68, 69, 80, 81, 82):
            self.assertIn("大收肌", rows[n]["协同分区"])
        self.assertIn("腓肠肌", rows[89]["协同分区"])
        for n in (90, 91, 92, 95, 96, 97, 98, 99, 100, 109):
            self.assertIn("腹内斜肌", rows[n]["协同分区"])

    def test_support_label_layout(self):
        from studio import assist_lines, layout
        for n, row in enumerate(CFG["动作"], 1):
            if not row.get("协同"):
                continue
            with self.subTest(n=n):
                lines = assist_lines(row["协同"])
                self.assertLessEqual(len(lines), 2)
                self.assertTrue(lines[0].startswith("协同 "))
                for line in lines:
                    self.assertLessEqual(layout.font(22, 1).getlength(line), 380)
                    self.assertFalse(line.startswith("、") or line.endswith("、"))
        text = "".join(assist_lines(CFG["动作"][32]["协同"]))
        for name in ("斜方肌中下束", "菱形肌", "肱二头肌", "大圆肌", "三角肌后束"):
            self.assertIn(name, text)

    def test_specific(self):
        self.assertEqual(find_profiles("对握的哑铃飞鸟、正手的飞鸟、俯身的哑铃提拉"), {11, 12, 13})
        self.assertEqual(find_profiles("仰卧绳索面拉、哑铃上斜卧推、反向卷腹"), {9, 17, 91})
        self.assertEqual(find_profiles("Ｔ 杠划船 和 RDL"), {39, 81})
        self.assertEqual(find_profiles("哑铃侧平举、提拉、划船、上斜史密斯卧推、单腿硬拉"), set())
        self.assertEqual(infer("视频", [(0, 80, "不要做杠铃卧推")], 90)[0][2], 0)
        self.assertEqual(infer("绳索下压", [(0, 80, "哑铃弯举")], 90)[0][2], 0)
        self.assertEqual(infer("03 哑铃罗马尼亚硬拉", [], 90)[0][2], 81)
        self.assertEqual(infer("视频", [(0, 80, "绳索面拉，躺在凳子上。")], 90)[0][2], 0)
        self.assertEqual(infer("视频", [(0, 80, "站姿绳索面拉。")], 90)[0][2], 51)

    def test_back_variants(self):
        for n, name in enumerate(["跪姿肘屈伸", "扶凳肘屈伸", "坐姿颈后臂屈伸肩胛前引", "开肘坐姿划船"], 101):
            with self.subTest(name=name):
                self.assertEqual(infer(name, [], 90)[0][2], n)
                row = CFG["动作"][n - 1]
                self.assertEqual(row["重点分区"], ["斜方肌中束" if n == 104 else "前锯肌"])
                self.assertIn("三角肌后束" if n == 104 else "肱三头肌", row["协同分区"])
                self.assertEqual(STAGES[n], "屈肘" if n == 104 else "伸肘")
        self.assertEqual(find_profiles("反向扶凳肘屈伸、背后扶凳肘屈伸、仰卧肘屈伸"), set())
        self.assertEqual(find_profiles("坐姿开肘划船"), {104})
        self.assertEqual(find_profiles("窄握坐姿划船"), {35})
        self.assertEqual(infer("坐姿颈后臂屈伸", [], 90)[0][2], 0)
        self.assertEqual(infer("".join(CFG["动作"][102]["标题"]), [], 90)[0][2], 103)
        self.assertEqual(infer("哑铃颈后臂屈伸", [], 90)[0][2], 64)
        self.assertEqual(infer("坐姿哑铃颈后臂屈伸", [], 90)[0][2], 64)
        for text, n in [("肩胛骨向前引", 103), ("感受前锯肌", 103), ("不要肩胛前引", 0)]:
            self.assertEqual(infer("坐姿颈后臂屈伸", [(0, 80, text)], 90)[0][2], n)
        self.assertEqual(infer("窄握坐姿划船", [(0, 80, "开肘坐姿划船")], 90)[0][2], 0)
        lines = [(0, 70, "跪姿肘屈伸"), (90, 150, "扶凳肘屈伸，前锯肌发力"),
                 (180, 250, "坐姿颈后臂屈伸"), (270, 350, "坐姿绳索开肘划船")]
        self.assertEqual([c[2] for c in infer("合集", lines, 360)], [101, 102, 0, 104])
        lines.insert(3, (253, 265, "肩胛前引"))
        ids = [c[2] for c in infer("合集", lines, 360)]
        self.assertEqual(ids, [101, 102, 103, 104])
        self.assertEqual(section(ids)[2], "今日练背")

    def test_upper_back(self):
        self.assertEqual(CFG["解剖分区"]["菱形肌"], ["rhomboids"])
        for n in (39, 40, 104, 105, 106):
            self.assertEqual(CFG["动作"][n - 1]["训练区域"], "中上背")
        self.assertIn("菱形肌", CFG["动作"][103]["协同分区"])
        self.assertEqual(CFG["动作"][104]["重点分区"], ["菱形肌"])
        for n in (104, 105):
            self.assertTrue(CFG["动作"][n - 1]["深层示意"])
        self.assertEqual(find_profiles("俯身哑铃划船"), {38})
        self.assertEqual(find_profiles("站姿绳索面拉"), {51})
        self.assertEqual(find_profiles("坐姿开肘划船"), {104})
        self.assertEqual(find_profiles("俯身哑铃开肘划船"), {105})
        self.assertEqual(find_profiles("站姿弹力带水平拉开"), {106})
        self.assertEqual(find_profiles("单臂俯身开肘哑铃划船、菱形肌训练、弹力带划船、开肘划船"), set())
        self.assertEqual(infer("俯身开肘哑铃划船", [], 100)[0][2], 105)
        self.assertEqual(infer("弹力带水平拉开", [], 100)[0][2], 106)
        self.assertEqual(infer("弹力带水平拉开", [(0, 80, "俯身开肘哑铃划船")], 100)[0][2], 0)
        names = ["俯身开肘哑铃划船", "弹力带水平拉开", "开肘坐姿划船"]
        ids = [r[2] for r in chapters("合集", [(90*i, 90*i+80, s) for i, s in enumerate(names)], 270)]
        self.assertEqual(ids, [105, 106, 104])
        self.assertEqual((STAGES[105], STAGES[106]), ("屈肘", "展臂"))

    def test_external_motions(self):
        from studio import panels

        entries = CFG["动作"][106:118]
        self.assertEqual(len(entries), 12)
        for i, row in enumerate(entries, 107):
            self.assertIn("动作来源", row)
            self.assertEqual(infer("".join(row["标题"]), [], 120)[0][2], i)
            sample = panels(i)
            self.assertFalse(np.array_equal(sample[0], sample[90]))
        self.assertEqual(find_profiles("标准俯卧撑"), {26})
        self.assertEqual(find_profiles("站姿哑铃侧平举"), {8})
        self.assertEqual(find_profiles("站姿徒手侧平举"), {112})
        self.assertEqual(find_profiles("开肘坐姿划船"), {104})
        for name in ("靠墙倒立撑", "垫高屈体俯卧撑", "低冲击开合跳", "平板支撑开合跳", "交叉开合跳"):
            self.assertFalse(find_profiles(name) & {107, 108, 110})
        names = ["屈体俯卧撑", "徒手俯身划船", "开合跳", "站姿徒手腿弯举"]
        lines = [(90*i, 90*i+82, name) for i, name in enumerate(names)]
        self.assertEqual([p[2] for p in infer("合练", lines, 360)], [107, 114, 110, 118])

    def test_side_bend(self):
        from motion import measure

        keys = np.zeros((33, 3))
        keys[[11, 12, 23, 24]] = [[12, 35, 1], [52, 35, 1], [12, 115, 1], [52, 115, 1]]
        self.assertEqual(measure("侧屈", keys, 0)[0], 0)
        keys[[11, 12], 0] += 30
        left = measure("侧屈", keys, 0)[0]
        keys[[11, 12], 0] -= 60
        self.assertGreater(left, 0.24)
        self.assertAlmostEqual(left, measure("侧屈", keys, 1)[0])
        keys[23] = keys[24]
        self.assertIsNone(measure("侧屈", keys, 0))

    def test_sections(self):
        names = ["上斜哑铃卧推", "反手引体向上", "哑铃前平举", "绳索下压", "保加利亚分腿蹲", "侧平板支撑"]
        clips = infer("合练", [(90*i, 90*i+80, s) for i, s in enumerate(names)], 540)
        ids = [part[2] for part in clips]
        self.assertEqual(ids, [17, 29, 46, 61, 73, 96])
        self.assertEqual(section(ids)[2], "今日训练")
        self.assertEqual(section([1, 8, 42])[2], "今日练肩")
        self.assertEqual(section([15, 16])[2], "今日练胸")

    def test_overview_title(self):
        import studio

        shoulder = [SimpleNamespace(profile=1)]
        back = next(i for i, row in enumerate(CFG["动作"], 1) if row["部位"] == "背")
        with TemporaryDirectory() as tmp, patch.object(studio, "TITLE_FILE", Path(tmp) / "标题.txt"):
            self.assertEqual(studio.overview_title(shoulder), "健身跟练—肩部")
            self.assertEqual(studio.overview_title([SimpleNamespace(profile=back)]), "健身跟练—背部")
            studio.TITLE_FILE.write_text("  动作分解—{部位}  ", "utf-8-sig")
            self.assertEqual(studio.overview_title(shoulder), "动作分解—肩部")
            self.assertEqual(studio.overview_title(shoulder, "周五训练"), "周五训练")
            self.assertEqual(studio.overview_title(shoulder, "专练{部位}"), "专练肩部")
            studio.TITLE_FILE.write_text("  ", "utf8")
            self.assertEqual(studio.overview_title(shoulder + [SimpleNamespace(profile=0)]),
                             "健身跟练—综合训练")

    def test_brand_on_all_templates(self):
        import ending
        import paper
        from finish import STYLES
        from studio import layout

        card = SimpleNamespace(no="01", n=90, profile=1, title=["颈伸肌", "激活"],
                               notes=[("讲解", "测试")] * 4, lines=[],
                               theme={"署名": "测试", "栏目": "测试", "英文栏名": "TEST"})
        cards = [card] * 11
        box = (52, 18, 436, 90)
        ref = ending.base(False).crop(box)
        self.assertGreater(len(ref.getcolors(20000)), 2)
        for style in STYLES.values():
            for start in (0, 10):
                page = style.overview(cards, start, title="健身跟练—背部基础动作和肩胛控制练习")
                self.assertEqual(ref.tobytes(), page.crop(box).tobytes())
            plate = layout.still(style.plate(card, 0, ""))
            error = np.abs(np.asarray(ref, dtype="int16") - np.asarray(plate.crop(box)))
            self.assertLess(error.mean(), 12)
            with patch.object(paper, "action_header", wraps=paper.action_header) as draw_header:
                style.plate(card, 0, "", title="自定义标题", number=7)
                draw_header.assert_called_once_with("自定义标题", 7)
            original = style.footer(card, 0, cards, 0)
            with patch.dict(card.theme, {"署名": "不显示的口播署名"}):
                self.assertTrue(np.array_equal(original, style.footer(card, 0, cards, 0)))

    def test_paper_and_classic(self):
        from finish import Film, PaperFilm, STYLES
        from sequence import NOTES_TOP, PAGE
        from studio import layout

        self.assertEqual(STYLES, {"paper": PaperFilm, "classic": Film})
        cards = []
        for i, n in enumerate([2, 17, 29, 46, 61, 73, 81, 91, 96, 100, 0], 1):
            cards.append(SimpleNamespace(
                no=f"{i:02}", n=90, profile=n,
                title=CFG["动作"][n - 1]["标题"] if n else ["动作", "示范"],
                notes=[("讲解", "测试文字")] * (1 + i % 4), theme={"署名": "测试"},
            ))
        for style in STYLES.values():
            self.assertEqual(style.overview(cards[:1]).size, (layout.W, layout.H))
            for start in range(0, len(cards), PAGE):
                self.assertEqual(style.overview(cards, start).size, (layout.W, layout.H))
            for index in (0, 1, 10):
                c = cards[index]
                self.assertEqual(style.footer(c, 0, cards, index).shape,
                                 ((layout.H - NOTES_TOP) * 3 // 2, layout.W))
        for i in (0, 1, 10):
            c = cards[i]
            with patch.object(layout, "txt", wraps=layout.txt) as draw:
                PaperFilm.plate(c, 0, "")
            words = [call.args[3] for call in draw.call_args_list]
            if c.profile:
                row = CFG["动作"][c.profile - 1]
                self.assertIn(row["训练区域"], words)
                self.assertIn(row["重点"], words)
                self.assertIn("深层透视" if row.get("深层示意") else "肌群示意", words)
                if row.get("协同"):
                    from studio import assist_lines
                    for line in assist_lines(row["协同"]):
                        self.assertIn(line, words)
            else:
                self.assertIn("跟练进度", words)
            before = PaperFilm.footer(c, 0, cards, i)
            after = PaperFilm.footer(c, 0, cards, i, finished=True)
            self.assertFalse(np.array_equal(before, after))

    def test_phase_reference_respects_cuts(self):
        c = SimpleNamespace(profile=1, n=10, parts=[(0, 20, 25), (5, 70, 75)])
        baseline, _ = phases(c)
        c.phase_reference = (71, np.array([0.2, 0.5, 0.7]))
        result, note = phases(c)
        np.testing.assert_allclose(result[:5], baseline[:5])
        np.testing.assert_allclose(result[6:9], c.phase_reference[1])
        self.assertEqual(note.count("复核轨迹"), 1)

    def test_tracking(self):
        for n, indices in [(14, (11, 13, 15)), (67, (23, 25, 27)), (81, (11, 23, 25))]:
            samples = []
            for i, angle in enumerate(np.linspace(1.0, 3.0, 40)):
                keys = np.zeros((33, 3))
                keys[list(indices)] = [[100, 50, 1], [100, 100, 1],
                                       [100 + 50*np.sin(angle), 100 - 50*np.cos(angle), 1]]
                samples.append((3*i, keys))
            _, curve = estimate(n, samples, 120, 0)
            self.assertLess(curve[0], 0.05)
            self.assertGreater(curve[-1], 0.95)
            inverse = {14: 53, 67: 78, 81: 93}[n]
            np.testing.assert_allclose(estimate(inverse, samples, 120, 0)[1], 1 - curve, atol=1e-6)
            self.assertIsNone(estimate(n, samples, 120, 1)[1])
        c = SimpleNamespace(profile=95, n=90, parts=[(0, 0, 90)])
        with patch("motion.track") as track:
            self.assertEqual(np.ptp(phases(c)[0]), 0)
            track.assert_not_called()


class EditingTests(unittest.TestCase):
    def setUp(self):
        text = [
            (0, "欢迎来到直播间。"), (4, "如果感到刺痛，"), (6, "请马上停止。"),
            (14, "双脚站稳，掌心向内。"), (16, "手腕保持中立。"), (18, "吸气，准备。"),
            (20, "呼气向外抬起。"), (22, "注意肘部位置。"), (24, "缓慢下放，还原。"),
            (26, "保持呼吸。"), (28, "持续发力。"), (30, "收紧。"),
            (38, "这样就行了。"), (41, "这样就行了。"),
            (46, "一共三组，每组十次。"), (52, "感谢观看，下期再见。"),
        ]
        self.start, self.end = 60 * FPS, 116 * FPS
        lines = [(self.start + t * FPS, self.start + (t + 2) * FPS, s) for t, s in text]
        self.unit = SimpleNamespace(lines=lines, plain="", synthetic=False, origin="外部字幕")

    def test_selection_and_source_times(self):
        parts, lines, reason = plan(self.unit, self.start, self.end)
        self.assertEqual(reason, "智能精剪")
        self.assertGreaterEqual(len(parts), 3)
        text = "".join(s for _, _, s in lines)
        for keep in ("如果感到刺痛，请马上停止。", "呼气向外抬起。", "一共三组，每组十次。"):
            self.assertIn(keep, text)
        self.assertNotIn("直播间", text)
        self.assertNotIn("再见", text)
        total = 0
        for pos, a, b in parts:
            self.assertEqual(pos, total)
            total += b - a
        self.assertLess(total, self.end - self.start)
        for x, y, s in lines:
            pos, a, _ = next(p for p in parts if p[0] <= x < y <= p[0] + p[2] - p[1])
            self.assertIn((x - pos + a, y - pos + a, s), self.unit.lines)

    def test_goal_before_demo(self):
        # 分散在主示范以外的多条讲解，只补一次明确、完整的目标。
        goals = [(7, 9, "这个练的就是我们的中背部和上背部。"),
                 (36, 38, "这个主要练上背。"), (42, 44, "一后仰又练到上背部了。")]
        self.unit.lines.extend((self.start + a*FPS, self.start + b*FPS, s) for a, b, s in goals)
        self.unit.lines.sort()
        parts, lines, reason = plan(self.unit, self.start, self.end)
        text = "".join(s for _, _, s in lines)
        self.assertEqual(reason, "智能精剪")
        self.assertIn(goals[0][2], text)
        self.assertNotIn(goals[1][2], text)
        self.assertNotIn(goals[2][2], text)
        self.assertIn("如果感到刺痛，请马上停止。", text)
        self.assertIn("呼气向外抬起。", text)
        self.assertIn("一共三组，每组十次。", text)
        self.assertEqual([a for _, a, _ in parts], sorted(a for _, a, _ in parts))

    def test_goal_scope_and_fragments(self):
        from smartcut import target_span
        for text in ("如果后仰就会练到上背。", "不要练上背。", "不是练上背。", "前者练的是上背。", "下一个动作练胸。"):
            self.assertIsNone(target_span([(0, 30, text)], []))
        self.assertEqual(target_span([(0, 45, "主要练的是"), (50, 85, "菱形肌。")], []), (0, 85))
        self.assertEqual(target_span([(0, 45, "主要练中背"), (46, 95, "和上背部。")], []), (0, 95))
        self.assertIsNone(target_span([(0, 30, "主要练上胸。")], [(0, 45)]))
        self.assertEqual(target_span([(0, 30, "目标肌群是股四头肌。")], []), (0, 30))

    def test_full_mode(self):
        parts, lines, reason = plan(self.unit, self.start, self.end, full=True)
        self.assertEqual(reason, "完整模式")
        self.assertEqual(parts, [(0, self.start, self.end)])
        self.assertEqual(lines, [(x - self.start, y - self.start, s) for x, y, s in self.unit.lines])

    def test_protected_clips(self):
        def unchanged(end):
            self.assertEqual(plan(self.unit, self.start, end)[0], [(0, self.start, end)])

        unchanged(self.start + 30 * FPS)
        for field, value in (("synthetic", True), ("plain", "文稿"), ("origin", "画面字幕识别")):
            with patch.object(self.unit, field, value):
                unchanged(self.end)
        for intro in ("保持30秒。", "五、四、三、二、一", "绳索下压、哑铃弯举。"):
            self.unit.lines[0] = (self.start, self.start + 2 * FPS, intro)
            unchanged(self.end)
        self.unit.lines = self.unit.lines[3:9]
        unchanged(self.start + 300 * FPS)
        self.unit.lines = []
        unchanged(self.end)

    def test_chapters(self):
        lines = [(0, FPS, "开始热身。"), (45*FPS, 46*FPS, "下一个动作，准备。")]
        ranges = chapters("视频", lines, 100*FPS)
        self.assertEqual([(a, b, n) for a, b, n, _ in ranges], [(0, 45*FPS, 0), (45*FPS, 100*FPS, 0)])
        named = [(0, FPS, "平板杠铃卧推。"), (40*FPS, 41*FPS, "仰卧绳索面拉。")]
        self.assertEqual([r[2] for r in chapters("视频", named, 100*FPS)], [14, 9])

    def test_clip_audio_images_poster_and_blank_subtitles(self):
        u = self.unit
        u.spec = SimpleNamespace(path=Path("视频.mp4"), voice=None)
        u.warnings = []
        for bad in ([], [(0, 3, 3)], [(0, 1, 21)], [(0, 2, 7), (5, 5, 8)], [(1, 3, 8)]):
            with self.assertRaises(ValueError):
                Clip(u, 0, 20, parts=bad)
        clip = Clip(u, 0, 20, parts=[(0, 2, 5), (3, 12, 17)])
        self.assertEqual(clip.n, 8)
        with TemporaryDirectory() as tmp:
            u.audiofile = Path(tmp) / "pcm.npy"
            pcm = np.tile(np.repeat(np.arange(20, dtype=np.float32), SPF), (2, 1))
            np.save(u.audiofile, pcm)
            sound = clip.audio()
            self.assertEqual(sound.shape, (2, 8 * SPF))
            np.testing.assert_array_equal(sound[0, SPF//2::SPF], [2, 3, 4, 12, 13, 14, 15, 16])

        def decode(view, a, b):
            view.box = None
            yield from enumerate(range(a, b))

        with patch.object(Clip, "_decode", decode):
            self.assertEqual(list(clip.images()), list(enumerate([2, 3, 4, 12, 13, 14, 15, 16])))
            self.assertEqual(poster_frame(clip), 13)
        dress(clip, 0, [(0, 1, "开头"), (5, 7, "收尾")])
        self.assertIn(3, [a for a, _, _, _ in clip.cues])


class WorkbenchDropTests(unittest.TestCase):
    @staticmethod
    def drop(files, truncate=0):
        import io
        import json
        import workbench

        manifest = {"files": [[name, len(data)] for name, data in files]}
        body = (json.dumps(manifest) + "\n").encode() + b"".join(data for _, data in files)
        return workbench.receive_drop(io.BytesIO(body[:len(body) - truncate]), len(body))

    def test_folder_with_sidecars_and_release(self):
        import workbench

        data = b"x" * (1024 * 1024 + 10)
        result = self.drop([("背部/01.mp4", data), ("背部/字幕/01.srt", b"srt"),
                            ("背部/01.wav", b"wav")])
        src = Path(result["src"])
        try:
            self.assertEqual(result["name"], "背部")
            self.assertEqual(result["items"], [["01.mp4", "01.wav", "01.srt"]])
            self.assertEqual((src / "01.mp4").read_bytes(), data)
        finally:
            workbench.api("release", {"src": str(src)})
        self.assertFalse(src.exists())

    def test_single_video_and_subtitle_share_the_video_name(self):
        import workbench

        result = self.drop([("反手下拉.mp4", b"video"), ("反手下拉.srt", b"subtitle")])
        self.addCleanup(workbench.api, "release", {"src": result["src"]})
        self.assertEqual(result["name"], "反手下拉.mp4")
        self.assertEqual(result["items"], [["反手下拉.mp4", "", "反手下拉.srt"]])

    def test_invalid_replacement_preserves_previous_file(self):
        import workbench

        result = self.drop([("高位下拉.mp4", b"original")])
        src = Path(result["src"])
        self.addCleanup(workbench.api, "release", {"src": str(src)})
        for name in ["only.srt", "../outside.mp4", "/outside.mp4", "C:\\outside.mp4"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.drop([(name, b"bad")])
        with self.assertRaises(ValueError):
            self.drop([("incomplete.mp4", b"partial")], truncate=1)
        self.assertEqual(src.read_bytes(), b"original")


if __name__ == "__main__":
    unittest.main()
