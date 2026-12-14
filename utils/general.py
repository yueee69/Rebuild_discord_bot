import contextlib
import os
import random
import json
from pathlib import Path
from typing import Union

from datetime import timezone ,timedelta, datetime
from nextcord import Color
from core import constants

class Toolkit():
    def __init__(self, message = None, debug=False):
        self.message = message
        self.debug = debug

    @classmethod
    def get_greeting(self) -> str:
        hour = self.get_period_time(only_hour = True)
        return "早安" if 5 <= hour < 12 else "午安" if 12 <= hour < 18 else "晚安"

    @classmethod
    def get_time(self) -> timedelta:
        tzinfo=timezone(timedelta(hours=constants.TIME_ZONE))
        return datetime.now(tzinfo)

    @classmethod
    def get_period_time(self, only_hour: bool = False) -> Union[tuple[int, int, str], int]:
        tzinfo=timezone(timedelta(hours=constants.TIME_ZONE))
        taipei_time = datetime.now(tzinfo)

        def trans_string(s: str) -> str:
            NORMAL = "0123456789"
            BOLD = "𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗"

            TABLE = s.maketrans(NORMAL, BOLD)
            return s.translate(TABLE)

        int_hour = taipei_time.hour
        if only_hour:
            return int_hour

        hour = trans_string(str(int_hour).zfill(2))
        minute = trans_string(str(taipei_time.minute).zfill(2))

        period = "𝐀𝐌" if int_hour < 12 else "𝐏𝐌"

        return hour,minute,period
    
    @staticmethod 
    def randomcolor() -> Color:
        while True:
            r = random.randint(0, 150)  # 避免 R 過高
            g = random.randint(50, 255)  # G 不能太低，避免暗紅
            b = random.randint(50, 255)  # B 不能太低，避免暗紅

            # 確保 G 和 B 至少有一個接近 R，避免「紅遠大於其他顏色」
            if abs(r - g) > 60 and abs(r - b) > 60:
                continue

            return Color.from_rgb(r, g, b)
    
    @staticmethod
    def is_custom_color(color: str) -> bool:
        """檢查字串是否為合法的 HEX 色碼"""
        if not color.startswith("#") or len(color) != 7:
            return True
        try:
            int(color[1:], 16)  # 嘗試將 #RRGGBB 轉換為 16 進制數字
            return False
        except ValueError:
            return True
    
    @classmethod
    def open_jsons(self, *names:str) -> list[dict]:
        jsons = []
        base_path = Path(__file__).resolve().parent.parent / "Json" 

        for name in names:
            json_path = base_path / name
            try:
                with json_path.open('r', encoding='utf-8-sig') as file:
                    jsons.append(json.load(file))
            except FileNotFoundError:
                raise FileNotFoundError(f'Cant find {name}')    
        
        return jsons[0] if len(jsons) == 1 else jsons
    
    @classmethod
    def dump_jsons(self, *file_pairs: tuple) -> bool:
        """寫入 Json/ 下的檔案：先寫暫存檔再替換，避免寫到一半崩潰留下殘缺檔。成功回傳 True。"""
        base_path = Path(__file__).resolve().parent.parent / "Json"
        try:
            pairs = [(name, data) for name, data in file_pairs]
        except (TypeError, ValueError):
            print(f"無法解包 {file_pairs} ，確認是否是 ('json_name.json', file) 的類型")
            return False

        for name, data in pairs:
            json_path = base_path / name
            tmp_path = json_path.with_name(json_path.name + ".tmp")
            try:
                with tmp_path.open("w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=4)
                os.replace(tmp_path, json_path)
            except (OSError, TypeError, ValueError) as exc:
                print(f"無法寫入 {name}: {exc}")
                with contextlib.suppress(OSError):
                    tmp_path.unlink()
                return False
        return True

    @classmethod
    def check_money_is_enough(self, money: int, price: int) -> bool:
        return money >= price
