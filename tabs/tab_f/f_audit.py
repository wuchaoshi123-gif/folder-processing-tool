# tabs/tab_f/f_audit.py
import re
import json
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from concurrent.futures import ThreadPoolExecutor, as_completed


class FAuditMixin:
    """F 菜单 — DeepSeek 俄语名称合规审查"""

    def _start_audit(self):
        if not self._all_rows:
            messagebox.showinfo("提示", "请先查询出结果")
            return

        # 获取配置
        from config_manager import load_config
        cfg = load_config()
        api_key = cfg.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            messagebox.showerror("错误", "未配置 DEEPSEEK_API_KEY，请在系统设置或 config.json 中配置！")
            return

        # 提取要审查的数据 (必须包含 rufanyi)
        to_audit = []
        for row in self._all_rows:
            ru = (row.get("rufanyi") or "").strip()
            if ru:
                to_audit.append(row)

        if not to_audit:
            messagebox.showinfo("提示", "当前查询结果中没有需要审查的俄语名称")
            return

        try:
            limit = int(self.audit_limit_var.get())
        except:
            limit = 200

        if len(to_audit) > limit:
            messagebox.showinfo("提示",
                                f"为了节省 API Token，本次仅审查前 {limit} 条数据。\n如需全部审查，请调大【最大处理数】。")
            to_audit = to_audit[:limit]

        if not messagebox.askyesno("确认审查",
                                   f"即将调用 DeepSeek 审查 {len(to_audit):,} 条数据，这会消耗 API Token。\n\n是否继续？"):
            return

        # 启动后台线程
        self.audit_btn_state(False)
        self.status_var.set("⚖️ 正在调用 AI 审查名称，请稍候...")

        threading.Thread(
            target=self._audit_worker,
            args=(to_audit, api_key),
            daemon=True
        ).start()

    def _audit_worker(self, data, api_key):
        results = []
        total = len(data)
        completed = 0

        # 初始化 DeepSeek 客户端
        from openai import OpenAI
        client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com")

        system_prompt = (
            "你是一个俄罗斯 Ozon 电商平台的合规专家。我会给你一个俄语商品名称。\n"
            "你的任务是清理该名称，确保其符合 Ozon 发布规范：\n"
            "1. 移除所有尺码（如 EU42, 38-42）、颜色（如 Красный, Black）。\n"
            "2. 移除夸大词（Лучший, Идеальный, Оригинал, Копия, Люкс）。\n"
            "3. 移除任何表情符号、特殊字符（如 【】、!!!、***）。\n"
            "4. 压缩多余的连续空格。\n"
            "5. 保留核心品名、材质、功能和品牌（如 Nike, Adidas）。\n"
            "6. 长度限制在 100 个字符以内。\n"
            "请直接输出清理后的纯文本，不要任何解释、前缀或引号。"
        )

        def _process_one(row):
            original = row.get("rufanyi", "").strip()
            try:
                resp = client.chat.completions.create(
                    model="deepseek-chat",
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": original}
                    ],
                    temperature=0.1,
                    max_tokens=120
                )
                new_name = resp.choices[0].message.content.strip()
                # 清理可能存在的首尾引号
                new_name = re.sub(r'^["\'「]|["\'」]$', '', new_name).strip()

                if new_name and new_name != original:
                    return {"id": row["id"], "old": original, "new": new_name}
            except Exception as e:
                print(f"[Audit] API 请求失败: {e}")
            return None

        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = {ex.submit(_process_one, row): row for row in data}
            for fut in as_completed(futures):
                completed += 1
                res = fut.result()
                if res:
                    results.append(res)
                if completed % 10 == 0 or completed == total:
                    self.app.root.after(0, lambda c=completed, t=total:
                    self.status_var.set(f"⚖️ AI 审查中... ({c}/{t}) 发现 {len(results)} 条需修改"))

        self.app.root.after(0, lambda: self._show_audit_preview(results))

    def _show_audit_preview(self, changes):
        self.audit_btn_state(True)
        if not changes:
            self.status_var.set("✅ 审查完成，所有名称均符合规范")
            messagebox.showinfo("审查完成", "所有名称均符合规范，无需修改。")
            return

        self.status_var.set(f"✅ 审查完成，发现 {len(changes)} 条需修改")

        win = tk.Toplevel(self.app.root)
        win.title("AI 名称审查预览")
        win.geometry("900x600")
        win.transient(self.app.root)

        info = ttk.Frame(win, padding=10)
        info.pack(fill="x")
        ttk.Label(info, text=f"DeepSeek 审查完毕。共发现 {len(changes)} 条名称存在合规风险。",
                  font=("", 11, "bold"), foreground="#C00000").pack(anchor="w")

        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)

        tree = ttk.Treeview(frame, columns=("id", "old", "new"), show="headings")
        tree.heading("id", text="ID")
        tree.heading("old", text="原始名称")
        tree.heading("new", text="优化后名称")
        tree.column("id", width=80, anchor="center")
        tree.column("old", width=350, anchor="w")
        tree.column("new", width=350, anchor="w")

        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        for item in changes[:200]:  # 预览最多显示 200 条
            tree.insert("", "end", values=(item["id"], item["old"], item["new"]))

        btn_frame = ttk.Frame(win, padding=10)
        btn_frame.pack(fill="x")

        ttk.Button(btn_frame, text="取消", command=win.destroy).pack(side="right", padx=4)
        ttk.Button(btn_frame, text="✔ 确认写入数据库",
                   command=lambda: (win.destroy(), self._apply_audit_changes(changes))
                   ).pack(side="right", padx=4)

    def _apply_audit_changes(self, changes):
        if not self._conn:
            return

        try:
            cur = self._conn.cursor()
            cur.execute("BEGIN")
            cnt = 0
            change_map = {}
            for c in changes:
                cur.execute("UPDATE products SET rufanyi = ? WHERE id = ?", (c["new"], c["id"]))
                cnt += cur.rowcount
                change_map[c["id"]] = c["new"]
            self._conn.commit()

            # 更新内存中的数据
            for row in self._all_rows:
                if row["id"] in change_map:
                    row["rufanyi"] = change_map[row["id"]]

            self._render_page()
            messagebox.showinfo("成功", f"已成功更新 {cnt} 条俄语名称！")
        except Exception as e:
            try:
                self._conn.rollback()
            except:
                pass
            messagebox.showerror("写入失败", str(e))

    def audit_btn_state(self, enabled):
        # 用于在处理时禁用按钮（可选，需在 _build_ui 里找到按钮实例化它）
        pass