"""엔진 AutomatedPerfTesting 플러그인 설정·실행 명령(순수).

- 엔진은 한 ini 안의 같은 섹션을 하나로 합치므로 공간별 블록을 여럿 두면 맨 뒤 것만 남음(ClearArray).
  그래서 블록은 하나, 지금 도는 공간 것으로 실행 직전에 쓰고 끝나면 되돌림(되돌리기는 runner)
- 실행 명령: Gauntlet 이 띄우는 인자와 같되 -deterministic(고정 시간 간격)은 빼서 실시간 재생
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import RENDER_SECTION, Variant

SEQUENCE_SECTION = (
    "/Script/AutomatedPerfTesting.AutomatedSequencePerfTestProjectSettings"
)
STATIC_SECTION = (
    "/Script/AutomatedPerfTesting.AutomatedStaticCameraPerfTestProjectSettings"
)
CONTROLLERS = {
    "sequence": "AutomatedSequencePerfTest",
    "static": "AutomatedPlacedStaticCameraPerfTest",
}
STATIC_TIME_KEYS = {
    "warmup_s": "WarmUpTime",
    "soak_s": "SoakTime",
    "cooldown_s": "CooldownTime",
}
BASE_CMDS = ("r.VSync 0", "t.MaxFPS 0", "r.GPUCsvStatsEnabled 1")


def obj_path(asset: str) -> str:
    """'/Game/A/B' → '/Game/A/B.B'(소프트 오브젝트 경로)"""
    leaf = asset.rsplit("/", 1)[-1]
    return asset if "." in leaf else f"{asset}.{leaf}"


class AptIni:
    """DefaultEngine.ini 의 자동 생성 블록(하나) 만들기·끼우기·빼기"""

    BEGIN = "; >>> run_space bench (자동 생성, 손으로 고치지 않음)"
    END = "; <<< run_space bench"
    _BLOCK_RE = re.compile(
        re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", re.DOTALL
    )

    @staticmethod
    def block(plan: dict) -> str:
        """계획 JSON → 방별 맵·시퀀스 짝, 고정 카메라 맵·시간·스크린샷 설정 블록"""
        m = obj_path(plan["map"])
        lines = [
            AptIni.BEGIN,
            f"[{SEQUENCE_SECTION}]",
            "!MapsAndSequencesToTest=ClearArray",
        ]
        for rid, room in sorted(plan["rooms"].items()):
            lines.append(
                f'+MapsAndSequencesToTest=(ComboName="{rid}",Map="{m}",'
                f'Sequence="{obj_path(room["sequence"])}")'
            )
        lines += [
            f"SequenceStartDelay={plan['sequence_start_delay_s']}",
            "CSVOutputMode=Separate",
            "",
            f"[{STATIC_SECTION}]",
            "!MapsToTest=ClearArray",
            f"+MapsToTest={m}",
            "bCaptureScreenshots=True",
        ]
        lines += [
            f"{STATIC_TIME_KEYS[k]}={v}"
            for k, v in sorted(plan["static_times"].items())
        ]
        lines += ["CSVOutputMode=Granular", AptIni.END]
        return "\n".join(lines) + "\n"

    @staticmethod
    def strip(text: str) -> str:
        """자동 블록을 뺀 본문(없으면 그대로)"""
        return AptIni._BLOCK_RE.sub("", text)

    @staticmethod
    def splice(text: str, block: str) -> str:
        """자동 블록을 바꾸거나(있으면) 끝에 붙임. 같은 섹션을 손으로 쓴 곳이 있으면 ValueError"""
        rest = AptIni.strip(text)
        for section in (SEQUENCE_SECTION, STATIC_SECTION):
            if f"[{section}]" in rest:
                raise ValueError(
                    f"DefaultEngine.ini 쓰기 실패: [{section}] 를 손으로 쓴 곳이 있음(자동 블록과 겹침), 지우고 다시 실행"
                )
        return rest.rstrip("\n") + "\n\n" + block


def apt_command(
    exe: Path, project: Path, controller: str, res: tuple[int, int], variant: Variant
) -> list[str]:
    """플러그인 테스트 컨트롤러로 게임 모드 실행(창 없이, 끝나면 컨트롤러가 스스로 종료)"""
    groups = [k for k in variant.cvars if k.startswith("sg.")]
    if groups:
        raise ValueError(
            f"실행 명령 만들기 실패: 확장성 그룹 명령 {groups} 는 GameUserSettings.ini 에 저장돼 다음 실행까지 바뀜, 개별 cvar 로 주기"
        )
    cmds = [*BASE_CMDS, *(f"{k} {v}" for k, v in variant.cvars.items())]
    bad = [c for c in cmds if "," in c]
    if bad:
        raise ValueError(
            f"실행 명령 만들기 실패: 콘솔 명령에 쉼표 {bad}(ExecCmds 구분자)"
        )
    cmd = [
        str(exe),
        str(project),
        "-game",
        "-RenderOffscreen",
        "-unattended",
        "-nosound",
        "-nosplash",
        f"-ResX={res[0]}",
        f"-ResY={res[1]}",
        "-ForceRes",
        f"-gauntlet={CONTROLLERS[controller]}",
        "-AutomatedPerfTest.TestID",
        "-AutomatedPerfTest.DoCSVProfiler",
        "-csvGpuStats",
        "-stdout",
        "-FullStdOutLogOutput",
        "-ExecCmds=" + ",".join(cmds),
    ]
    cmd += [f"-ini:Engine:[{RENDER_SECTION}]:{k}={v}" for k, v in variant.ini.items()]
    return cmd
