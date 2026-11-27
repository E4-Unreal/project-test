# 공간 파이프라인

현실 공간 하나(`spaces/<id>/`)를 블렌더 부품 모델링 → 언리얼 Level Instance 레벨로 옮기는 범용 도구다. 도구 코드에는
공간 이름이 없고, 공간별 값은 모두 `spaces/<id>/` 의 YAML 에 있다. 공간 폴더 작성 절차는 `spaces/README.md`.

## 구성

| 구성 | 맡는 일 |
|---|---|
| `spacekit/floorplan.py` | `floorplan.yaml` 읽기·검증, 벽(L 연장), 방 윤곽, 경계 벽, 개구부·소속 방 |
| `spacekit/scene.py` | `scene.yaml` 읽기·검증, 빠진 값 기본값 |
| `spacekit/parts.py` | 상자 조립 형상(벽·문·창·LED·바닥·천장·기둥), 메시 이름, 유리 분리(Nanite) |
| `spacekit/open_pose.py` | 문 `swing`·창 `operation` → 열린 자세 |
| `spacekit/model.py` | `build_model(space_dir) -> Model`(부품·배치·촬영 시점) |
| `blender_build_parts.py` | 블렌더(bpy): 부품 → `build/<id>/parts.blend` + `fbx/*.fbx` |
| `unreal/ue_build_level.py` | 에디터 Python: FBX 임포트, 공용 재질, LI 레벨·메인 맵 |
| `unreal/ue_check_level.py` | 배치 1:1, 메시 경계·Nanite·충돌, 유리 부착, `expect.yaml` 독립 기준, 열림 방향, 트레이스, LI 로드, 기본 맵 |
| `unreal/ue_capture.py` | 촬영(확장성 단계별 실내, 위 시점, 열림 미리보기) |
| `run_space.py` | 단계 실행(창 없이), 결과 JSON 판정 |

`spacekit` 은 PyYAML 만 쓰는 순수 패키지라 블렌더(3.13)·언리얼(3.11)·pytest 가 같은 코드를 읽는다.
PyYAML 은 `pipeline/.pylib`(gitignore)에 둔다.

## 명령(저장소 루트에서)

```bash
uv run --script pipeline/run_space.py <id> setup          # 처음 한 번: 블렌더 파이썬으로 pyyaml==6.0.3 을 .pylib 에 설치
uv run --script pipeline/run_space.py <id> all            # parts → level → check → capture
uv run --script pipeline/run_space.py <id> {parts|level|check|capture} \
  [--blender EXE] [--editor EXE] [--project .uproject] [--scalability 0,1,2,3,4] [--rebuild-shared] [--timeout s]
uvx --with pyyaml==6.0.3 --with psutil pytest -q pipeline/tests   # 공간마다 expect.yaml 로 매개변수화
```

- 블렌더·에디터 위치: 인자 → `BLENDER_EXE`·`UE_EDITOR_EXE` → 알려진 설치 경로(에디터는 `.uproject` 의 엔진 버전).
  프로젝트는 `--project`·`UE_PROJECT`, 기본 `Test/Test.uproject`.
- 창 없이(`CREATE_NO_WINDOW`, 에디터 `-RenderOffscreen -unattended`) 실행한다.
- 판정은 결과 JSON(`build/<id>/results/<단계>.json`)의 `ok` 로 한다. 단계 시작 전에 그 파일을 지우고 실행 nonce
  (`SPACE_RUN_NONCE`)를 대조하므로 묵은 결과를 읽지 않는다. 에디터 종료 코드(139 등)는 쓰지 않는다.
- 로그: `build/<id>/logs/<단계>.log`(표준 출력), `<단계>-editor.log`(에디터 로그 `-ABSLOG`).
- stdout 예: `{"space":"dt-space","steps":{"parts":{"ok":true,"parts":43,"s":3.4},…},"ok":true}`
- 증분 실행은 없다(매번 전체 재생성, 사용자 결정: 최적화는 나중).

## 생성물

| 위치 | 내용 | git |
|---|---|---|
| `build/<id>/` | `parts.blend`, `fbx/`, `results/*.json`, `shots/*.png`, `logs/` | 무시 |
| `/Game/Spaces/<AssetName>/` | `Meshes/SM_<AssetName>_…`, `LevelInstances/LI_<AssetName>_Building`, `Maps/L_<AssetName>` | 일반 git |
| `/Game/Spaces/Shared/Materials/` | `M_Space_Master`, `MI_Space_<재질 칸>`, `M_Space_Glass` | 일반 git |

- `level` 단계는 `/Game/Spaces/<AssetName>` 를 통째로 다시 만든다. 공용 재질은 에셋 단위로 없을 때만 만들고,
  `--rebuild-shared` 를 줄 때만 지우고 다시 만든다.
- `AssetName` 은 `scene.yaml` 의 `asset_name`, 없으면 공간 id 의 PascalCase(`lab-room` → `LabRoom`).
- 액터 태그: `Space:<id>`, `Space.Elem:<원본 ID>`, `Space.Kind:<종류>`.
- 재현성: `.blend`·FBX 는 바이트가 아니라 형상이 같게 다시 나온다. `results/parts.json` 에 블렌더·PyYAML 버전,
  입력 YAML sha256, 부품별 형상 해시(꼭짓점 0.1 mm + 면 + 재질 칸), FBX sha256 을 남긴다.

## 레벨 구성

- 메인 맵 `L_<AssetName>`: `Building/LI_<AssetName>_Building`(Level Instance 1개), `Environment/`(해·하늘·안개·후처리),
  `Gameplay/PlayerStart`.
- LI 안 폴더: `Structure/{Floor,Walls,Ceiling,Columns}`, 방마다 `<방 폴더>/{Doors/<ID>, Windows/<ID>, Lighting}`.
- 문은 문틀 + 문짝 L·R(피벗=경첩 축), 창은 틀(고정 유리 포함) + 여닫는 칸마다 창짝. 문짝·창짝은 Movable, 상자 충돌.
- 유리는 `<부품>_Glass` 메시(Nanite 아님)로 떼어 같은 피벗으로 본체 액터에 붙인다. 본체는 Nanite 를 켠다.
  상자 몇 개짜리 메시라 Nanite 의 성능 이득은 작을 것으로 보며, GPU 시간은 재지 않았다.

## 알려진 제약

- **직사각형 방만** 지원한다(축 정렬 4꼭짓점). 그 밖의 윤곽은 오류로 막는다.
- **쌍여닫이만** 지원한다(`swing: double-left|double-right`). 외여닫이는 문짝 2장 구조와 맞지 않아 오류다.
- **두 방 사이 벽**의 개구부는 `scene.yaml` `opening_rooms` 가 없으면 오류다.
- **Packed Level Actor** 는 만들지 않는다. 메시를 묶는 함수(`FPackedLevelActorUtils`)가 에디터 Python 에 노출되지 않는다.
  필요하면 에디터 UI 의 Packed Level Actor 생성 메뉴로 만든다(이 흐름에서 확인하지 않음).
- **무인 실행 확장성 Low**: `-unattended` 는 확장성이 Low 로 잡혀 Lumen GI 가 꺼진다(아래 향한 천장이 검게 나옴).
  촬영은 `--scalability` 단계(기본 3)로 바꿔 찍고 끝나면 `sg.*` 값을 시작 전 값으로 되돌린다. 천장 밝기 기준(띠 평균
  휘도 60/255)은 기본 단계에만 적용한다.
- **새 메시의 충돌은 첫 틱 뒤에 생긴다**: 방금 임포트한 메시는 비동기 빌드가 끝나는 틱 전까지 물리 상태가 없어
  트레이스가 빗나간다. 검사는 레벨을 연 뒤 틱을 기다려서 한다(같은 경로에 옛 캐시가 있으면 동기 검사도 우연히 맞는다).
- 창호 치수(틀 단면, 문짝 비전 유리 위치 등)는 `parts.py` 의 가정 상수다. 창호 타입 `spec.yaml` 로 옮기는 것은 다음 계획.
