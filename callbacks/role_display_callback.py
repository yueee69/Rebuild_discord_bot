import colorsys

from views.role_display_view import Create

from nextcord import Interaction

from core import constants

class Main_hindler:
    @staticmethod
    def main(interaction: Interaction):
        roles = Role_tool.get_role_info(interaction.guild)
        return Create.get_components(roles, interaction)

class Role_tool:
    DO_NOT_ROLE = constants.DO_NOT_ROLE
    SEPARATOR = " •─────── ⋅ ☾ ⋅ ───────•"
    GRAY_SATURATION = 0.15      # 飽和度低於此值視為灰階
    HUE_BUCKET_DEGREES = 15     # 色相每 15 度視為同色系，同色系內再依亮度排

    @staticmethod
    def get_role_info(guild: object) -> list[dict]:
        """
        把role轉換成符合PAGE_EMBED_CREATER的設計
        每組：分隔線(field name) + @身分組與色碼(field value)
        mention 要放在 value（field name 不會渲染 mention），會以身分組顏色顯示
        """
        roles = sorted(Role_tool._filter_valid_roles(guild.roles), key=Role_tool._sort_key)
        return [
            {
                "name": Role_tool.SEPARATOR,
                "value": f"{role.mention}\n`{Role_tool._get_role_hex_color(role)}`",
            }
            for role in roles
        ]

    @staticmethod
    def _sort_key(role: object) -> tuple:
        """
        排序規則（目標：依視覺顏色找身分組，像色環一樣相近的排在一起）：
        1. 有顏色的身分組，依色相排列（紅→橙→黃→綠→青→藍→紫）
        2. 同色系內，由深到淺（亮度）
        3. 灰階（白、灰、黑）接在有顏色的後面，由亮到暗
        4. 沒設定顏色的身分組放最後
        5. 都相同時依名稱排序，確保每次順序一致
        """
        r, g, b = role.color.to_rgb()
        if (r, g, b) == (0, 0, 0):
            return (2, 0, 0, role.name)
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if s < Role_tool.GRAY_SATURATION or l > 0.95 or l < 0.05:
            return (1, -l, 0, role.name)
        return (0, int(h * 360 // Role_tool.HUE_BUCKET_DEGREES), l, role.name)

    @staticmethod
    def _filter_valid_roles(roles: list) -> list:
        result = []
        for role in roles:
            if role.name not in Role_tool.DO_NOT_ROLE and role.name != "@everyone" and not role.is_bot_managed():
                result.append(role)
        return result

    @staticmethod
    def _get_role_hex_color(role: object) -> str:
        """
        返回身分組的 Hex 顏色
        """
        rgb = role.color.to_rgb()
        return '#{:02x}{:02x}{:02x}'.format(*rgb)
