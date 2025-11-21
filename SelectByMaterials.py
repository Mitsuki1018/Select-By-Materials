bl_info = {
    "name": "Select Objects by Materials",
    "author": "Murasaki Mitsuki",
    "version": (1, 7, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Select by Materials",
    "description": "Select objects by materials with multi-select UI list (manual refresh, shift-range, ctrl-toggle).",
    "category": "Object",
}

import bpy
from bpy.types import Panel, PropertyGroup, UIList, Operator
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    PointerProperty,
    StringProperty,
    IntProperty,
)

# =========================================================
# オブジェクト選択を実際に反映する関数
# =========================================================

def apply_material_selection(context):
    """現在選択されているマテリアルに基づいて、オブジェクト選択を更新"""
    scene = context.scene
    settings = scene.mat_selector_settings

    # 必ず Object モードに戻す
    if context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except:
            # 何かの事情でモード変更できなければ中断
            return

    view_layer = context.view_layer

    # まず全解除＆アクティブをリセット
    bpy.ops.object.select_all(action='DESELECT')
    view_layer.objects.active = None

    # 選択されているマテリアルを取得
    selected_mats = [
        item.mat for item in settings.materials
        if item.is_selected and item.mat
    ]

    # 何も選択されていなければここで終わり（完全に空の状態）
    if not selected_mats:
        return

    active_obj = None

    # 選択されているマテリアルを使っているオブジェクトだけ選択
    for obj in view_layer.objects:
        if obj.type != 'MESH':
            continue

        has_target_mat = False
        for slot in obj.material_slots:
            if slot.material and slot.material in selected_mats:
                has_target_mat = True
                break

        if has_target_mat:
            obj.select_set(True)
            if active_obj is None:
                active_obj = obj

    # 最初の1つをアクティブに設定
    if active_obj is not None:
        view_layer.objects.active = active_obj
    else:
        view_layer.objects.active = None


# =========================================================
# プロパティクラス
# =========================================================

class MATSEL_MaterialItem(PropertyGroup):
    mat: PointerProperty(
        name="Material",
        type=bpy.types.Material
    )

    # 表示用の名前（mat.nameをコピーしておく）
    display_name: StringProperty(name="Name")

    # そのマテリアルが「選択対象」かどうか
    is_selected: BoolProperty(
        name="Selected",
        description="Use this material for object selection",
        default=False,
    )


class MATSEL_Settings(PropertyGroup):
    materials: CollectionProperty(type=MATSEL_MaterialItem)

    # UIList 用のアクティブインデックス
    active_index: IntProperty(
        name="Active Index",
        default=0,
    )

    # 直近クリックした行（補助用）
    last_clicked_index: IntProperty(
        name="Last Clicked Index",
        default=-1,
    )

    # Shift 範囲選択用のアンカー（最初にクリックした位置）
    anchor_index: IntProperty(
        name="Anchor Index",
        default=-1,
    )


# =========================================================
# マテリアルリスト再構築
# =========================================================

def rebuild_material_list_for_scene(scene, keep_selection=True):
    """
    シーン内で使われているマテリアル一覧を再収集して、
    scene.mat_selector_settings.materials を更新する。

    keep_selection=True: 以前ONだったものを名前で復元。
    """
    if not scene or not hasattr(scene, "mat_selector_settings"):
        return

    settings = scene.mat_selector_settings

    # 以前チェックされていたマテリアル名を記録
    prev_selected_names = set()
    if keep_selection:
        for item in settings.materials:
            if item.is_selected and item.display_name:
                prev_selected_names.add(item.display_name)

    settings.materials.clear()

    used_mats = set()

    # シーン内のオブジェクトからマテリアルを収集
    for obj in scene.objects:
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            if slot.material:
                used_mats.add(slot.material)

    # 名前順でソートして格納
    for mat in sorted(used_mats, key=lambda m: m.name):
        item = settings.materials.add()
        item.mat = mat
        item.display_name = mat.name
        # 以前選択されていたマテリアル名ならチェック状態を維持
        item.is_selected = mat.name in prev_selected_names

    # インデックスの範囲調整
    if settings.active_index >= len(settings.materials):
        settings.active_index = max(0, len(settings.materials) - 1)

    if len(settings.materials) == 0:
        settings.last_clicked_index = -1
        settings.anchor_index = -1
    else:
        if settings.last_clicked_index >= len(settings.materials):
            settings.last_clicked_index = settings.active_index
        if settings.anchor_index >= len(settings.materials):
            settings.anchor_index = settings.active_index


# =========================================================
# 更新ボタン用オペレーター
# =========================================================

class MATSEL_OT_RefreshMaterials(Operator):
    """シーン内で使われているマテリアル一覧を更新"""
    bl_idname = "matsel.refresh_materials"
    bl_label = "Refresh Materials"

    def execute(self, context):
        scene = context.scene
        rebuild_material_list_for_scene(scene, keep_selection=True)
        self.report({'INFO'}, "Material list refreshed.")
        return {'FINISHED'}


# =========================================================
# クリック用オペレーター（Shift/Ctrl対応）
# =========================================================

class MATSEL_OT_ClickMaterial(Operator):
    """UIリストの行をクリックしたときの処理（単/Shift/Ctrlクリック）"""
    bl_idname = "matsel.click_material"
    bl_label = "Click Material Item"
    bl_options = {'INTERNAL'}

    index: IntProperty()

    def invoke(self, context, event):
        scene = context.scene
        settings = scene.mat_selector_settings
        items = settings.materials
        idx = self.index

        if idx < 0 or idx >= len(items):
            return {'CANCELLED'}

        shift = event.shift
        ctrl = event.ctrl

        # --------------------------------------------------
        # Shift+クリック : 範囲選択（アンカーは固定）
        # --------------------------------------------------
        if shift:
            # アンカーが未設定なら、今の行 or 直近クリック位置をアンカーにする
            if settings.anchor_index < 0 or settings.anchor_index >= len(items):
                if 0 <= settings.last_clicked_index < len(items):
                    settings.anchor_index = settings.last_clicked_index
                else:
                    settings.anchor_index = idx

            anchor = settings.anchor_index

            start = min(anchor, idx)
            end = max(anchor, idx)

            # 範囲のみ ON、それ以外 OFF
            for i, it in enumerate(items):
                it.is_selected = (start <= i <= end)

        # --------------------------------------------------
        # Ctrl+クリック : 単一トグル（アンカー更新）
        # --------------------------------------------------
        elif ctrl:
            items[idx].is_selected = not items[idx].is_selected
            # Ctrlクリックした行を新しいアンカーにする
            settings.anchor_index = idx

        # --------------------------------------------------
        # 通常クリック : その行だけ ON（アンカー更新）
        # --------------------------------------------------
        else:
            for i, it in enumerate(items):
                it.is_selected = (i == idx)
            # 通常クリックした行を新しいアンカーにする
            settings.anchor_index = idx

        # 共通処理：アクティブ/直近クリックを更新
        settings.active_index = idx
        settings.last_clicked_index = idx

        # オブジェクト選択に反映
        apply_material_selection(context)

        return {'FINISHED'}


# =========================================================
# UIList（スクロール可能なリスト）
# =========================================================

class MATSEL_UL_MaterialList(UIList):
    """スクロール可能なマテリアルリスト"""

    bl_idname = "MATSEL_UL_materials"

    def draw_item(
        self, context, layout, data, item, icon,
        active_data, active_propname, index
    ):
        mat_item = item

        row = layout.row(align=True)

        # 選択されている行は背景色を変える（強調表示）
        if mat_item.is_selected:
            row.alert = True

        op = row.operator(
            "matsel.click_material",
            text=mat_item.display_name,
            emboss=True,
            icon='MATERIAL',
        )
        op.index = index


# =========================================================
# パネル
# =========================================================

class MATSEL_PT_Panel(Panel):
    bl_label = "Select for Material"
    bl_idname = "MATSEL_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Select for Material"  # Nキーサイドバーのタブ名

    @classmethod
    def poll(cls, context):
        # Objectモードのときだけ表示
        return context.mode == 'OBJECT'

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        settings = scene.mat_selector_settings

        # 更新ボタン
        row = layout.row(align=True)
        row.operator("matsel.refresh_materials", icon="FILE_REFRESH")

        layout.separator()

        col = layout.column(align=True)

        if not settings.materials:
            col.label(text="No materials. Click Refresh.", icon="INFO")
            return

        # UIList：rows=8 くらいにして、スクロールバー付き表示
        col.template_list(
            "MATSEL_UL_materials",
            "",
            settings,
            "materials",
            settings,
            "active_index",
            rows=8,
        )


# =========================================================
# register / unregister
# =========================================================

classes = (
    MATSEL_MaterialItem,
    MATSEL_Settings,
    MATSEL_OT_RefreshMaterials,
    MATSEL_OT_ClickMaterial,
    MATSEL_UL_MaterialList,
    MATSEL_PT_Panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.mat_selector_settings = PointerProperty(type=MATSEL_Settings)


def unregister():
    if hasattr(bpy.types.Scene, "mat_selector_settings"):
        del bpy.types.Scene.mat_selector_settings

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
