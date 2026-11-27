"""열린 에디터에서 토글 그룹 켜기·끄기(에디터 도구, 맵 저장 없음).

- 출력 로그(Python): py "<이 파일 절대 경로>" <그룹> on|off [공간 id]
  예: py "C:/…/pipeline/unreal/ue_toggle_group.py" ceiling off
- 공간 id 를 빼면 열린 월드의 모든 공간이 대상
- 에디터 임시 숨김만 바꿔 레벨을 저장해도 숨김이 남지 않음(컴포넌트 visibility 는 건드리지 않음)
- 에디터를 끄지 않음(run_and_quit·quit_editor 경로 안 씀)
"""

import os
import sys

import unreal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_common as uc

GROUPS = uc.GROUPS

_GROUP_CHOICES = "|".join(GROUPS)
USAGE = (
    f'사용법: py "<경로>/ue_toggle_group.py" <그룹 {_GROUP_CHOICES}> on|off [공간 id]'
)


def parse_args(argv: list) -> tuple:
    """[그룹, on|off, (공간 id)] → (그룹, 켜기 여부, 공간 id 또는 None)"""
    if len(argv) not in (2, 3) or argv[1] not in ("on", "off"):
        raise ValueError(USAGE)
    if argv[0] not in GROUPS:
        raise ValueError(f"그룹 {argv[0]!r} 모름(허용 {list(GROUPS)}). {USAGE}")
    return argv[0], argv[1] == "on", (argv[2] if len(argv) == 3 else None)


def main(argv: list) -> int:
    try:
        group, visible, space_id = parse_args(argv)
    except ValueError as e:
        unreal.log_error(str(e))
        return 2
    n = uc.set_group_visible(space_id, group, visible, components=False)
    total = len(uc.group_actors(space_id, group))
    state = "켬" if visible else "끔"
    unreal.log(f"토글 그룹 {group} {state}: 대상 {total}, 바뀐 액터 {n}")
    if total == 0:
        unreal.log_warning(
            f"토글 그룹 {group} 액터 없음: 공간 맵(L_<AssetName>)이 열려 있는지 확인"
        )
    return 0


main(sys.argv[1:])
