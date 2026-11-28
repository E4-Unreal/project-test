"""토글 그룹: 촬영·에디터에서 함께 켜고 끄는 배치 묶음(액터 태그 Space.Group:<그룹>).

- 천장(ceiling)과 천장 부착 장치(ceiling_devices)를 따로 둬 "천장만 숨기고 장치는 보이기"가 가능
- 종류 → 그룹 대응은 MOUNT_GROUPS 한 곳. 붙은 유리는 본체 그룹을 물려받음(model._split_glass)
"""

from __future__ import annotations

CEILING = "ceiling"
CEILING_DEVICES = "ceiling_devices"
GROUPS = (CEILING, CEILING_DEVICES)
# 배치 종류 → 그룹(천장에 붙는 장치 종류가 늘면 여기에 추가)
MOUNT_GROUPS: dict[str, tuple[str, ...]] = {
    "ceiling": (CEILING,),
    "led": (CEILING_DEVICES,),
    "rect_light": (CEILING_DEVICES,),
}


def groups_for(kind: str) -> tuple[str, ...]:
    """배치 종류의 그룹(없으면 빈 튜플)"""
    return MOUNT_GROUPS.get(kind, ())
