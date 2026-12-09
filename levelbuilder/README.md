# 공간 파이프라인

현실 공간 하나(`spaces/<id>/`)를 블렌더 부품 모델링 → 언리얼 Level Instance 레벨로 옮기는 범용 도구다. 도구 코드에는
공간 이름이 없고, 공간별 값은 모두 `spaces/<id>/` 의 YAML 에 있다. 공간 폴더 작성 절차는 `spaces/README.md`.

## 구성

| 구성 | 맡는 일 |
|---|---|
| `lb_plan/floorplan.py` | `floorplan.yaml` 읽기·검증, 벽(L 연장), 방 윤곽, 경계 벽, 개구부·소속 방 |
| `lb_plan/scene.py` | `scene.yaml` 읽기·검증, 빠진 값 기본값 |
| `lb_plan/parts.py` | 상자 조립 형상(벽·문·창·LED·바닥·천장·기둥), 메시 이름, 유리 분리(Nanite) |
| `lb_plan/groups.py` | 토글 그룹(천장·천장 장치)과 배치 종류 대응 |
| `lb_plan/motion.py` | 문 `swing`·창 `operation`·`open_to` → 열린 자세, 언리얼 계약 동작으로 변환(`to_contract`) |
| `lb_plan/model.py` | `build_model(space_dir) -> SpaceModel`(부품·배치·묶음 packed·unit·loose·문창 단위·촬영 시점) |
| `lb_plan/manifest.py` | SpaceModel → LevelBuilder 조립 명세 JSON(키 순서·반올림 고정, 재질은 자리만) |
| `lb_blender.py` | 블렌더(bpy): 부품 → `build/<id>/parts.blend` + `fbx/*.fbx` |
| `unreal/lb_build.py` | 에디터 Python: 공용 재질, 조립 명세(재질 경로 채움) → `ULevelBuilder`(플러그인), 메인 맵 |
| `unreal/lb_check.py` | 건물 원본·공간 레벨·메인 맵 3단계: 배치 1:1, PLA 인스턴스 수, 문창 BP·계약 구현체·부품, 메시 경계·Nanite·충돌, `expect.yaml` 독립 기준, 트레이스, 열림 방향(계약으로), LI 로드, 기본 맵 |
| `unreal/lb_capture.py` | 촬영(확장성 단계별 실내, 위 시점 그룹 숨김·토글 검사, 열림 미리보기), 잔상 진단(`ghost`) |
| `unreal/lb_toggle.py` | 열린 에디터에서 토글 그룹 켜기·끄기(저장 안 함) |
| `unreal/shot_image.py` | 촬영 PNG 지표(띠 휘도, 두 장 평균 절대 차이), 토글 검사 쌍·기준 |
| `lb_bench/config.py` | 벤치 설정: `bench_defaults.yaml` + `scene.yaml` `bench:` 합치기·검증, 판(`spNN`·진단 판) |
| `lb_bench/plan.py` | 방별 카메라(지정·촬영 시점·방 가운데)·여유 검사·시퀀스 키 → 계획 JSON(UE 좌표) |
| `lb_bench/apt.py` | AutomatedPerfTesting ini 블록(지금 도는 공간 하나), 게임 실행 명령 |
| `lb_bench/csvprof.py` | CSV 프로파일 한 번 파싱 → 구간·0.5 s 묶음·요약·GPU 패스 |
| `lb_bench/quality.py` | 화질 지표(numpy SSIM·PSNR·저하율) |
| `lb_bench/runner.py` | 해상도 × 판 실행, 출력 모으기, ini 쓰기·복원(백업), 판마다 결과 저장·재개 |
| `lb_bench/report.py` | 가성비 판정, 배율 적용 확인, 그래프·비교 이미지 |
| `unreal/lb_bench_sequence.py` | 에디터 Python: 계획 JSON 대로 벤치 시퀀스(회전·여닫이, 구간 마커)·벤치 맵·고정 카메라만 만듦 |
| `lb_plan/opening_camera.py` | 개구부 여닫이 촬영 카메라(앞뒤 두 면, 열린 부품까지 담는 거리, 공간 부족 시 시야각 확대, 건물 밖 여유) |
| `lb_bench/opening.py` | 여닫이 시퀀스 계획(10 s 타임라인 한 주기, OpenAmount 키, 마커, 대표 프레임, 판정 기준) |
| `lb_bench/video.py` | 여닫이 카메라 영상 좌우 합성(왼쪽 push·오른쪽 pull, imageio-ffmpeg, 증분) |
| `lb_bench/archive.py` | 녹화 실행 결과 보관(결과 JSON 에 적힌 영상·대표 프레임·판정만, 본 checkout `Test/Saved/LevelBuilder`) |
| `lb.py` | 단계 실행(창 없이), 결과 JSON 판정, bench·bench-report 진입 |

`lb_plan` 은 PyYAML 만 쓰는 순수 패키지라 블렌더(3.13)·언리얼(3.11)·pytest 가 같은 코드를 읽는다.
PyYAML 은 `levelbuilder/.pylib`(gitignore)에 둔다.

## 명령(저장소 루트에서)

```bash
uv run --script levelbuilder/lb.py <id> setup          # 처음 한 번: 블렌더 파이썬으로 pyyaml==6.0.3 을 .pylib 에 설치
uv run --script levelbuilder/lb.py <id> all            # parts → level → check → capture
uv run --script levelbuilder/lb.py <id> ghost [--ghost-variants current,fxaa]   # 카메라 이동 잔상 진단(all 에 없음)
uv run --script levelbuilder/lb.py <id> bench [--variants sp100,sp50] [--resolutions 1280x720] [--resume]  # 방별 성능·화질(all 에 없음)
uv run --script levelbuilder/lb.py <id> bench-report [--force]               # 측정 없이 보고서만(결과 같으면 건너뜀)
uv run --script levelbuilder/lb.py <id> {bench-seq|record}   # 언리얼 테스트 실행기(구간 FPS / MRQ 영상·판정), bench 가 준비한 시퀀스로
uv run --script levelbuilder/lb.py <id> archive [--results-dir 폴더] [--force]   # 녹화 결과 보관(record 끝에도 자동)
uv run --script levelbuilder/lb.py <id> {parts|level|check|capture} \
  [--blender EXE] [--editor EXE] [--project .uproject] [--scalability 0,1,2,3,4] [--rebuild-shared] [--timeout s]
uvx --with pytest-xdist --with pyyaml==6.0.3 --with psutil --with numpy --with pillow --with matplotlib --with imageio-ffmpeg   pytest -n auto --dist loadfile -q levelbuilder/tests   # 공간마다 expect.yaml 로 매개변수화
```

- 블렌더·에디터 위치: 인자 → `BLENDER_EXE`·`UE_EDITOR_EXE` → 알려진 설치 경로(에디터는 `.uproject` 의 엔진 버전).
  프로젝트는 `--project`·`UE_PROJECT`, 기본 `Test/Test.uproject`.
- 창 없이(`CREATE_NO_WINDOW`, 에디터 `-RenderOffscreen -unattended`) 실행한다.
- 판정은 결과 JSON(`build/<id>/results/<단계>.json`)의 `ok` 로 한다. 단계 시작 전에 그 파일을 지우고 실행 nonce
  (`SPACE_RUN_NONCE`)를 대조하므로 묵은 결과를 읽지 않는다. 에디터 종료 코드(139 등)는 쓰지 않는다.
- 로그: `build/<id>/logs/<단계>.log`(표준 출력), `<단계>-editor.log`(에디터 로그 `-ABSLOG`).
- 언리얼 단계는 에디터 로그를 읽어 재질 사용 플래그 경고(`MapCheck: Warning: … bUsedWithNanite 사용 플래그가 빠져`)가
  1건이라도 있으면 실패로 본다. 그 밖의 `Warning:`·`Error:` 줄 수는 결과의 `editor_log` 에 남긴다.
- stdout 예: `{"space":"dt-space","steps":{"parts":{"ok":true,"parts":43,"s":3.4},…},"ok":true}`
- 단계 증분 실행은 없다(매번 전체 재생성, 사용자 결정: 최적화는 나중). 예외: bench 는 `--resume`, bench 보고서는 결과가 같으면 건너뜀.

## 생성물

| 위치 | 내용 | git |
|---|---|---|
| `build/<id>/` | 다시 만들 수 있는 작업 폴더: `parts.blend`, `fbx/`, `results/*.json`, `shots/*.png`, `logs/`, 녹화 프레임·영상(실행마다 덮어씀) | 무시 |
| 본 checkout `Test/Saved/LevelBuilder/<AssetName>/Runs/<YYYYMMDD-HHMMSS>_<커밋 7자>/` | 테스트 결과 보관: 합성·회전 영상(`videos/`), 카메라별 영상(`videos/cameras/`), 대표 프레임(`keep/`), 판정·측정 JSON, 벤치 보고서, `manifest.json`(커밋·파일 해시·판정 요약) | 무시(`Saved/`) |
| `/Game/Spaces/<AssetName>/` | `Meshes/SM_<AssetName>_…`, `LevelInstances/LI_<AssetName>_{Building,Space}`, `Blueprints/{BPP_<AssetName>_Building,BP_<AssetName>_<Door\|Window>_<W>x<H>_<해시>}`, `Maps/L_<AssetName>` | 일반 git |
| `/Game/Spaces/Shared/Materials/` | `M_Space_Master`, `MI_Space_<재질 칸>`, `M_Space_Glass` | 일반 git |

- 테스트 결과 보관(`archive`, `record` 끝에 자동): 언리얼이 만든 결과라 엔진 관례대로 프로젝트 `Saved/` 아래에 둔다(엔진 자동화
  `Saved/Automation`, MRQ 기본 `Saved/MovieRenders`, 이 플러그인 Tools 메뉴 `Saved/LevelBuilder/<Asset>/`). `build/` 와 `Saved/` 는
  패키징이 지우지 않지만 worktree 마다 따로라 worktree 를 지우면 사라지므로, worktree 에서 돌려도 본 checkout 의 `Test/Saved` 에 쓴다
  (`LB_TEST_RESULTS_DIR`·`--results-dir` 로 바꿈). 녹화 결과 JSON 에 적힌 파일만 고르므로 옛 실행의 다른 이름 영상은 빠지고,
  같은 녹화 결과(JSON 해시)는 다시 복사하지 않는다. `Saved/` 를 통째로 지우면 함께 지워지니 오래 남길 실행은 따로 옮긴다.
- `level` 단계는 `/Game/Spaces/<AssetName>` 를 통째로 다시 만든다. 공용 재질은 에셋 단위로 없을 때만 만들고,
  `--rebuild-shared` 를 줄 때만 지우고 다시 만든다. 예외로, 이미 있는 재질에 필요한 사용 플래그가 디스크에 없으면 플래그만
  켜고 저장한다(결과 `shared_materials.upgraded`): 마스터는 Nanite(`bUsedWithNanite`)·인스턴스 메시
  (`bUsedWithInstancedStaticMeshes`, PLA 가 ISM 으로 그림), 유리는 인스턴스 메시. 에디터는 시작 맵을 읽을 때 플래그를
  메모리에서만 켜고 경고를 내므로, 판단은 메모리 값이 아니라 디스크 `.uasset` 로 한다(처음 한 번은 경고가 난 뒤 저장된다).
- 조립 명세 `results/level_manifest.json` 은 `lb_build.py` 가 쓰고 `ULevelBuilder` 가 읽는다. 형식은
  `Test/Plugins/LevelBuilder/README.md`.
- `AssetName` 은 `scene.yaml` 의 `asset_name`, 없으면 공간 id 의 PascalCase(`lab-room` → `LabRoom`).
- 액터 태그: `Space:<id>`, `Space.Elem:<원본 ID>`, `Space.Kind:<종류>`, 토글 그룹이 있으면 `Space.Group:<그룹>`.
- 재현성: `.blend`·FBX 는 바이트가 아니라 형상이 같게 다시 나온다. `results/parts.json` 에 블렌더·PyYAML 버전,
  입력 YAML sha256, 부품별 형상 해시(꼭짓점 0.1 mm + 면 + 재질 칸), FBX sha256 을 남긴다.

## 레벨 구성

- 메인 맵 `L_<AssetName>`: `Building/LI_<AssetName>_Space`(Level Instance 1개), `Environment/`(해·하늘·안개·후처리),
  `Gameplay/PlayerStart`.
- 배치는 셋으로 묶는다(`lb_plan/model.py` `Placement.bundle`).
  - packed: 그룹이 없는 고정 메시(벽·바닥·기둥, 열리는 칸이 없는 창 N5). `LI_<AssetName>_Building` 원본 레벨에 놓고
    Packed Level Actor `BPP_<AssetName>_Building` 으로 묶는다(메시·재질마다 ISM 하나).
  - unit: 열리는 칸이 있는 개구부 전체(틀·문짝·창짝·유리). 문·창 BP 하나가 된다. 같은 내용(부품 메시·상대 변환·동작·클래스)이면
    BP 를 공유한다(dt-space 문 3개 → `BP_DtSpace_Door_160x210_<해시>` 1개).
  - loose: 조명과 토글 그룹(천장, 천장 장치). PLA 는 조명을 담지 못하고 액터 태그도 잃는데, 천장 숨김이 태그로 찾으므로 따로 둔다.
- `LI_<AssetName>_Space`: `Structure/BPP_<AssetName>_Building`(PLA), 문·창 BP 인스턴스(`Door_<ID>`·`Window_<ID>`,
  폴더 `<방 폴더>/{Doors,Windows}/<ID>`), loose 액터(`Structure/Ceiling`, 방마다 `<방 폴더>/Lighting`).
- 문은 문틀 + 문짝 `Left`·`Right`(피벗=경첩 축), 창은 틀(고정 유리 포함) + 여닫는 칸마다 창짝. BP 의 메시 컴포넌트 이름은 원래
  배치 라벨의 끝(`Left`·`Top_Right`·`Frame_Glass`)이고, 검사·촬영은 `<Door|Window>_<ID>_<컴포넌트>` 를 라벨로 쓴다.
  부품 이름은 IFC 위치(역할은 계약 `Panel`, Leaf·Sash 라는 말은 쓰지 않음):
  - 문: 문 단위 로컬 +Y 가 열리는 쪽(IFC 와 같음). `double-left` 는 벽 방향·개구부 시작점 원점, `double-right` 는 벽 방향 + 180°·
    끝점 원점이다. 그래서 `Left` 는 늘 열리는 쪽을 보고 왼쪽(로컬 x 0 경첩, 비전 유리 붙음)이고 메시를 두 swing 이 같이 쓴다
    (`SM_<Asset>_DoorPanel_<w>x<h>_Left|Right`). 여는 방향은 swing 과 무관하게 `Left` 반시계, `Right` 시계(로컬 +Y 쪽).
  - 창: 칸 위치 `<행>_<열>`. 행은 아래부터 `Bottom·Middle·Top`, 열은 실내에서 바깥을 본 `Left·Middle·Right`(바깥이 벽 오른쪽
    법선 쪽이면 열 0 이 `Right`). 한 칸뿐인 축은 빼고 1×1 은 `Middle`, 넷 이상인 축은 `Row1…`·`Col1…`. dt-space 창은 모두
    열 0 = `Right` 라 N1 `Bottom`, N2 `Bottom_Right`·`Bottom_Left`·`Top_Right`, N3·N4 `Top_Right`·`Top_Left` 다.
  문짝·창짝과 그 유리는
  Movable, 상자 충돌. 문·창은 계약(`ILevelBuilderOpening`)으로 연다: 기본 구현은 BP 에 붙은 `ULevelBuilderOpeningComponent`.
- 열림 동작·BP 클래스 설정: `floorplan.yaml` 개구부 `open_angle`·`open_to`(창)·`open_distance`·`parent`·`component`,
  `scene.yaml` `opening_defaults`·`level_builder`(규칙은 `spaces/README.md`).
- 유리는 `<부품>_Glass` 메시(Nanite 아님)로 떼어 같은 피벗으로 본체에 붙인다(BP 는 본체 컴포넌트 아래, PLA 안은 같은 자리).
  본체는 Nanite 를 켠다.
  상자 몇 개짜리 메시라 Nanite 의 성능 이득은 작을 것으로 보며, GPU 시간은 재지 않았다.
- 천장은 슬래브 외곽과 같은 판 하나(`Ceiling_<슬래브 id>`)로, 벽·기둥 윗면까지 덮는다(방 구분은 벽). 방마다 천장고가
  다르면 오류다. 실측 천장고(아래면)에서 위로 0.2 m(천장 속 공간 포함, 가정) 닫힌 상자다. 석고보드 한 장 두께(9.5 mm)는 Lumen
  거리장에 잡히지 않아 빛이 샐 수 있어 쓰지 않는다. 막힌 천장은 위 시점에서 촬영할 때 그룹 토글로 숨긴다.
- 조명(RectLight·해·하늘광)은 모두 Movable 이다. 이 프로젝트는 Lumen(`r.DynamicGlobalIlluminationMethod=1`)에 정적 조명을
  끈 상태(`r.AllowStaticLighting=False`, UE 5.7 기본 프로젝트 값)라 굽는 조명이 없다. 예전 RectLight 아이콘의 빨간 X 는
  기본 mobility(Stationary)인 RectLight 9개가 반경 900 cm 로 서로 겹쳐 Stationary 겹침 한도(4개)를 넘은 탓으로 본다(확인 못 함).
  굽는 조명이 필요하면 Lumen 을 끄는 프로젝트 단위 결정이 먼저다.

## 카메라 여유 공간(벽 투과 방지)

- 카메라는 렌즈 앞 near clip(엔진 기본 10 cm)보다 가까운 면을 그리지 않는다. 눈이 벽·기둥에 그보다 가까우면 돌릴 때 너머가
  보이고, 칸막이(8 cm)는 통째로 뚫려 보인다.
- 규칙(`lb_plan/camera.py`): 눈 둘레 반경 `하우징 반지름 + near clip + 여유(0.02)` 안에 벽·기둥·천장·바닥이 없어야 한다.
  이 반경이 비면 어느 방향으로 돌려도 투과가 없다.
  - 모델을 만들 때 모든 실내 촬영 시점을 검사하고, 어기면 오류로 멈춘다.
  - 자동 시점은 모서리 눈이 기둥 등에 막히면 방 안쪽으로 옮긴다.
  - `check` 단계는 실제 충돌 형상으로 6 방향 트레이스를 쏴 한 번 더 확인한다.
- 촬영 시점(사람 눈높이, 전역 near clip): 반경 0.12 m.
- 나중의 CCTV: 카메라별 near clip(SceneCapture·CineCamera 의 커스텀 near clip, 예 2 cm)을 쓰면 벽에 붙일 수 있다.
  - 참고 스펙 ipTIME C500-Outdoor(도면 추정): 돔 반지름 44 mm → 반경 8.4 cm, 벽면에서 회전축 약 87 mm 라 들어맞는다.
  - 회전형(팬 350°·틸트 90°)은 회전축 기준으로 본다.
  - near clip 을 전역으로 줄이는 방법은 깊이 정밀도가 떨어져 쓰지 않는다.

## 토글 그룹

- 그룹: `ceiling`(천장), `ceiling_devices`(천장 부착 장치: LED·RectLight, 나중의 에어컨·센서). 종류 → 그룹은
  `lb_plan/groups.py` 의 `MOUNT_GROUPS` 한 곳이고, 붙은 유리는 본체 그룹을 물려받는다. 액터에 `Space.Group:<그룹>` 태그로 붙는다.
- 아웃라이너 폴더(`Structure/Ceiling`, 방별 `Lighting`)는 그대로다. 그룹은 폴더와 별개인 태그다. 런타임 UI 가 나중에 이 태그로
  "천장만 숨기고 장치는 보이기"를 할 수 있게 둔 데이터일 뿐이고, 런타임 코드는 없다.
- 촬영: `scene.yaml` `captures[].hide` 의 그룹만 숨기고 찍은 뒤 되돌린다(저장 안 함). 자동 시점의 위 시점은 `hide: [ceiling]`.
  같은 시점에서 숨김만 다른 사진 쌍은 평균 절대 차이가 기준 이상이어야 한다(천장 차이 10/255, 그 밖은 같은 설정 두 장 차이의 3배).
- 열린 에디터: 출력 로그(Python)에서 `py "<저장소>/levelbuilder/unreal/lb_toggle.py" ceiling off`(다시 켜기는 `on`,
  공간 하나만은 끝에 공간 id). 에디터 임시 숨김만 바꿔 맵을 저장해도 숨김이 남지 않고, 에디터를 끄지 않는다.
- **데이터 레이어는 쓰지 않는다.** 데이터 레이어는 World Partition 맵에서만 동작해 메인 맵과 Level Instance 구성을 바꿔야
  하고, Level Instance 안 액터별 데이터 레이어에도 알려진 문제가 있다.

## 알려진 제약

- **직사각형 방만** 지원한다(축 정렬 4꼭짓점). 그 밖의 윤곽은 오류로 막는다.
- **쌍여닫이만** 지원한다(`swing: double-left|double-right`). 외여닫이는 문짝 2장 구조와 맞지 않아 오류다.
- **두 방 사이 벽**의 개구부는 `scene.yaml` `opening_rooms` 가 없으면 오류다.
- **LevelBuilder 플러그인이 필요하다**: `level` 단계는 플러그인 C++(`ULevelBuilder`)로 메시 임포트·PLA·문창 BP 를 만든다.
  에디터 타깃(`TestEditor`)을 빌드하지 않았거나 플러그인이 꺼져 있으면 `unreal.LevelBuilder 없음` 오류로 멈춘다.
- **무인 실행 확장성 Low**: `-unattended` 는 확장성이 Low 로 잡혀 Lumen GI 가 꺼진다(천장이 간접광 없이 검게 나옴).
  촬영은 `--scalability` 단계(기본 3)로 바꿔 찍고 끝나면 `sg.*` 값을 시작 전 값으로 되돌린다. 천장 밝기 기준(띠 평균
  휘도 60/255)은 기본 단계에만 적용한다.
- **새 메시의 충돌은 첫 틱 뒤에 생긴다**: 방금 임포트한 메시는 비동기 빌드가 끝나는 틱 전까지 물리 상태가 없어
  트레이스가 빗나간다. 검사는 레벨을 연 뒤 틱을 기다려서 한다(같은 경로에 옛 캐시가 있으면 동기 검사도 우연히 맞는다).
- 창호 치수(틀 단면, 문짝 비전 유리 위치 등)는 `parts.py` 의 가정 상수다. 창호 타입 `spec.yaml` 로 옮기는 것은 다음 계획.
- **Lumen 하드웨어 레이 트레이싱은 끈다**(`DefaultEngine.ini` `r.Lumen.HardwareRayTracing=False`, check 가 확인). 켜면
  천장을 올려다볼 때 가운데에 어두운 사각 얼룩이 생기고, 카메라를 돌리면 그 얼룩이 겹쳐 남는다(사용자 에디터에서 본 잔상).
  `ghost` 진단에서 하드웨어 경로만 켜고 끈 비교: 회전 멈춘 직후 차이 8.28 → 2.14, 올려다본 천장 휘도 96 → 137, 천장 얼룩
  2.81 → 1.54(0~255). TSR 대신 TAA·FXAA 는 얼룩·잔상이 그대로라 원인이 아니다. 얼룩이 생기는 내부 원인(Nanite 대체
  메시·RT 프록시 등)은 확인하지 못했다.
- 게임 모드 정지 FPS 측정(옛 `perf`, 2026-11-28 780M): 현재 31.4 FPS, 가장 큰 패스 Lights 18 ms(RectLight 9개
  셰이딩·그림자), 레이 트레이싱 전체 끔은 차이 없음. 창 모드와 오프스크린 차이는 흔들림 수준(31.4 대 30.8 FPS)이라
  `perf` 는 없애고 `bench --variants`(판: `spNN`, `rt_off`·`vsm_off`·`shadows_off`·`smrt_low`·`lumen_off`)로 합쳤다.
  명령줄 `-csvCaptureFrames` 는 UE 5.7 에서 RHI 초기화 전 레이 트레이싱 확인 어서션으로 바로 죽는다(플러그인은 맵 로드 뒤 시작).
- `bench` 비교(방별, 창 없이): 엔진 AutomatedPerfTesting 플러그인(실험 단계, `Test.uproject` 에서 켬)의 테스트
  컨트롤러로 돈다. 다른 공간도 코드는 그대로, `scene.yaml` `bench:` 만 바꾼다(공용 기본값 `bench_defaults.yaml`).
  - 계획(`lb_bench/plan.py`, 순수): 방마다 고정 카메라(지정 `cameras` → 실내 촬영 시점 → 방 가운데), 카메라마다 정면·
    올려다보기(`static_lookup_pitch`, 기본 60°) `<방>_<카메라>_front|lookup`. 회전 시퀀스는 방마다 하나이고 눈은 방 가운데
    (다른 자리는 `turn_eye: [x, y]`), 높이 `eye_z`(1.6 m), 시야각 90°, 긴 축 방향에서 시작한다(옛 `sequence_camera` 는
    오류: 촬영 시점 회전은 방 일부만 보였다). 설정 좌표(m)를 UE 좌표(cm)로 바꾼 뒤 각도를 구한다(Y 반전). 눈이 그 방 밖이거나
    벽·기둥·천장·바닥과 0.12 m(전역 near clip 0.10 + 여유) 안이면 오류(회전 눈은 `turn_eye` 로 옮기라고 안내).
    결과 `results/bench_plan.json`.
  - 회전 모양(`segments`, 기본 87 s): 예열 10 s → 수평 한 바퀴 24 s(+360°) → 위로 1 s(+30°) → 위 한 바퀴 24 s →
    아래로 2 s(−60°) → 아래 한 바퀴 24 s → 멈춤 2 s. 위·아래 30° 는 사용자가 정하지 않아 잡은 값이다. 키는 회전 구간마다
    90° 간격이다(오일러 원값 LINEAR 보간이라 360° 를 키 둘로 걸면 제자리 정지·역회전).
  - 준비(에디터 Python `lb_bench_sequence.py`): 계획대로 시퀀스와 메인 맵 사본 `Bench/L_<Asset>_Bench`(PlayerStart 를
    슬래브 아래로 옮겨 기본 폰(구)이 안 보임, 고정 카메라)를 만든다. 저장소에 넣지 않고 매번 만든다.
  - 설정: 엔진은 한 ini 의 같은 섹션을 합쳐 공간별 블록을 여럿 둘 수 없다. 그래서 `DefaultEngine.ini` 에 지금 도는 공간의
    블록(`; >>> lb bench`) 하나를 실행 직전에 쓰고, 끝나면(실패해도) 원문 바이트 그대로 되돌린다. 원문은
    `build/<id>/DefaultEngine.ini.bak` 에 남겨 강제 종료로 못 되돌렸으면 다음 `bench` 시작 때 먼저 복원한다. 저장소의
    ini 에는 블록이 없는 것이 기준이다.
  - 실행: 해상도 × 판마다(순차, GPU 독점) `-game -RenderOffscreen -gauntlet=AutomatedSequencePerfTest`(구간 FPS,
    세 회전 구간은 0.5 s 묶음별 FPS·GPU 패스)와 `-gauntlet=AutomatedPlacedStaticCameraPerfTest`(카메라별 FPS·엔진
    스크린샷)를 띄운다. 판이 끝날 때마다 `results/bench_runs.json` 을 원자적으로 쓰고(계획 해시 포함), 사진은
    `bench/<방>/<해상도>_<결과 키>/`(같은 판 반복은 `sp100#2` → `sp100_2`). `--resume` 은 계획 해시가 같을 때만
    끝난 판(결과 있고 오류 없음)을 건너뛴다.
  - 보고서(`bench-report`, bench 끝에도 자동): 기준 판(`sp100` 첫 실행) 대비 고정 카메라 스크린샷의 화질 저하율
    (1-SSIM, %)·PSNR, 노이즈 바닥(기준 판 반복끼리의 저하율), 가성비 지점(저하율 ≤ 노이즈 바닥 + 1 %p 중 FPS 최고)과
    그 판의 회전 구간별 0.5 s 묶음 FPS 최솟값(`turn_min_fps`, 가장 무거운 방향). 화질은 정지 화질 기준(TSR 수렴 뒤)이다. 로그의 `r.ScreenPercentage` 는 명령
    메아리일 뿐이라, 배율을 낮출수록 기본 패스·TSR GPU 시간이 줄어드는지(노이즈 허용) 검사해 어긋나면 경고한다.
    결과 `results/bench_quality.json`·`bench_quality.png`·`bench_compare_<방>_<해상도>_<카메라>.png`, 결과가 같으면
    다시 그리지 않는다(`--force`).
  - Gauntlet(`RunUAT RunUnreal -build=editor`)으로도 돌지만, 패키징 빌드(Client 역할)를 전제로 결과를 거둬 에디터
    빌드에서는 CSV 가 임시 폴더와 함께 지워진다. 그래서 컨트롤러를 직접 띄운다. 서버에서도 같은 명령으로 돌릴 수 있지만
    렌더링은 GPU 가 필요하다(`-nullrhi` 는 그리지 않아 측정 불가).
  - 플러그인 기본 설정 `APT.DynamicRes.LockedScreenPercentage=60` 은 `-AutomatedPerfTest.LockDynamicRes` 를 줄 때만
    걸린다(안 줌).
  - 이전 방식에서 버린 것: 무비 캡처(고정 시간 간격에 GPU 2 배, 사진에 색 점), OS 화면 캡처(창 필요).
- 여닫이 테스트 시퀀스(`LS_<Asset>_Bench_Open_<ID>_<사례>`, 개구부·사례마다, `bench` 준비 때 함께 만듦): 10 s = 예열 3 s →
  한 주기 7 s(닫힘 1 → 여는 중 2 → 열림 1 → 닫는 중 2 → 끝 닫힘 1 s). 시퀀스가 구동 액터(`LevelBuilderOpeningDriver`,
  TestTools 모듈, Spawnable)의 `OpenAmount` 에 키를 달고, 구동 액터가 `Space.Elem:<ID>` 태그 액터에 계약으로 전한다.
  - 카메라 두 대가 같은 한 주기를 찍는다. 면 이름은 `push`(밀려 나가는 쪽에 서서 열리는 방향을 봄: 부품 이름 좌우 = 화면 좌우,
    창은 보통 실내)·`pull`(열려 나오는 쪽). 시퀀스의 카메라 바인딩 이름이 면 이름이고 둘 다 끝까지 Spawn 된다. 카메라 컷은
    0~끝 `push` 하나라 실시간 측정(bench)은 `push` 한 화면만 그린다(FPS 영향 없음). 녹화(record)는 MRQ 모든 카메라 렌더
    (`bRenderAllCameras`)로 두 카메라를 같은 순간에 찍고, `lb.py record` 가 좌우로 붙여(왼쪽 `push`, 오른쪽 `pull`)
    `videos/open_<ID>_<사례>.mp4`(3840×1080 H.264)를 만든다. 카메라별 영상은 `videos/cameras/open_<ID>_<사례>_<면>.mp4`.
    - MRQ 는 카메라 컴포넌트 바인딩(부모 = 카메라 액터)으로 카메라를 찾고 부모 바인딩 이름을 `{camera_name}` 에 쓴다. 템플릿
      컴포넌트로는 바인딩이 생기지 않아(2026-11-29 실측: `main_camera` 하나만 렌더) 임시 카메라 액터로 Spawnable 을 만든다.
    - 렌더 시간은 카메라 수만큼 곱절이다(D1 `All` 10 s 두 카메라 55 s, 2026-11-29). 합성은 입력 해시 증분이라 다시 돌려도
      바뀐 사례만 다시 붙인다(`--force` 는 전부).
  - 사례(`lb_bench/opening.py`): 움직이는 부품(문짝·창짝)마다 한 짝만 여는 사례(구동 액터 `TargetPart`) + 둘 이상이면 동시(`All`,
    개구부 전체). 사례 이름은 부품 이름이다. 움직이는 부품이 하나면 `All` 하나. dt-space 는 D1~D3 `Left`·`Right`·`All`, N1 `All`,
    N2 `Bottom_Left`·`Bottom_Right`·`Top_Right`·`All`, N3·N4 `Top_Left`·`Top_Right`·`All` 로 20개. 개구부 ID 에는 `_` 를 쓸 수 없다
    (실행기가 `_Bench_Open_` 뒤 첫 `_` 로 ID 와 사례를 가른다). 영상 이름은 `open_<ID>_<사례>`.
  - 판정(실행기, 사례마다):

    | 항목 | 기준 | 근거 |
    |---|---|---|
    | 움직임 | 면마다 판정 상자 안 max(닫힘 대 여는 중, 닫힘 대 열림) > 10/255 | 화면 |
    | 제자리 복귀 | 매 주기 움직이는 부품 전체가 기준 대비 ≤ 0.1 cm·0.1° | 부품 자세 |
    | 사례 부품만 열림 | 열림 때 사례 부품 ≥ 1 cm 또는 ≥ 1°, 나머지 움직이는 부품 ≤ 0.1 cm·0.1° | 부품 자세 |
    | 대상 찾음 | 녹화 로그에 `LEVELBUILDER_DRIVER_NO_TARGET` 없음 | 로그 |
    | 전체 보임·색 점 0·프레임 수·카메라 영상 | 면마다 | 화면 |

    - 카메라·전체 보임은 개구부 전체 상자(`faces[면].screen_box`), 움직임 화소 차이는 그 사례에서 움직이는 부품과 자식 유리만
      쓸고 지나가는 상자(`cases[사례].judge_box[면]`, 고정 틀·칸 제외) 안에서 잰다(미닫이 `All` 은 끝까지 열면 두 짝이 자리를
      바꿔 열림이 닫힘과 비슷해 여는 중도 본다).
    - 부품 자세: 구동 액터가 값 0 인 틱에 움직이는 부품의 상대 변환을 기준으로 잡고, 1 에 닿은 첫 틱(open)·다시 0 에 닿은 첫 틱
      (return)에 기준 대비 cm·도를 녹화 로그 표지 `LEVELBUILDER_DRIVER_POSE` 로 남긴다. 기준값은 계획 `pose_*`.
    - 화소 복귀(닫힘 대 끝 닫힘)를 합격에서 뺀 이유: 사례별 실행(아래)의 실패 3건은 문 위치가 아니라 끝 닫힘 프레임 전체가 고르게
      밝은 Lumen 밝기 지연이었고, 화소 밝기는 품질 설정·스트리밍·GPU 종류에 따라 PC 마다 갈린다("컴퓨터마다 사양이 달라서 판정이
      달라지면 그건 제대로 된 판정이 아니야", 2026-11-29). 그래서 `returned_pixels` 참고값으로만 남긴다.
  - 카메라(`lb_plan/opening_camera.py`): 면마다 상자 중심 높이에서 정면, 틀과 열린 문짝·창짝이 쓸고 지나가는 상자가 시야각 90°
    (16:9) 안에 여유 10 % 로 다 들어오는 최소 거리. pull 면은 상자가 카메라 앞 0.3 m 보다 가깝지 않게 더 물린다. 방 안에서
    공간이 모자라면 벽 앞 여유까지만 물리고 시야각을 최대 110° 까지 넓히며, 그래도 안 되면 `full: false` 와 이유를 남긴다.
    건물 밖 카메라는 벽 바깥면(중심선 ± 두께/2)·건물 외곽에서 여유 반경 0.12 m 이상이어야 한다. dt-space 는 7개 개구부의
    두 면 모두 90° 로 전체가 보인다.
  - 측정·녹화는 언리얼 테스트 실행기(`LevelBuilderTest` 커맨드릿, `lb.py <id> bench-seq|record`)가 한다. 계획은
    `results/bench_plan.json` 의 `openings`. 결과는 `results/levelbuilder/`(JSON, `videos/`, `keep/` 대표 프레임)이고, 실행마다
    본 checkout `Test/Saved/LevelBuilder/<Asset>/Runs/` 에 보관한다(위 생성물 절).
  - 첫 실행(2026-11-29, dt-space, 1080p sp50·블러 끔, `-mode=all`): bench 9개 모두 CSV·구간 FPS(여닫이 구간 39~58 FPS,
    구동 액터 대상 없음 0). record 9개 모두 영상(여닫이 17 s·510장, 회전 31 s·930장), 색 점 0, 14개 면 모두 전체 보임.
    판정 실패 2건(종료 코드 2):
    - N1 움직임: 두 면 8.8·8.4 < 10. 창이 실제로 열리는 것은 대표 프레임으로 확인했다. 움직이는 칸(위걸이 0.43 m)이 창 전체 상자의
      일부라 상자 평균이 낮다(판정 영역을 움직이는 부품으로 좁힐지는 정하지 않음).
    - D1 back 면 제자리 복귀: 2.54 > 2. 문 자리 차이가 아니라 화면 전체가 고르게 밝아졌다(평균 +1.37). 문을 연 동안 들어온
      빛을 Lumen GI 가 닫힌 뒤 0.5 s 안에 다 되돌리지 못한 것으로 본다.
  - 사례별 실행(2026-11-29, 같은 조건, `-mode=all`, 35 분 13 초): 시퀀스 22개(여닫이 20 + 회전 2). bench 22개 모두 CSV·구간
    FPS(여닫이 구간 35.5~58.3 FPS, 대상 없음 0). record 22개 모두 영상(여닫이 17.0 s·510장, 회전 31.0 s·930장), 색 점 0,
    40개 면 모두 전체 보임. 사례 이름은 그때 이름(`LeafL`·`Sash_10` …)이다. 움직임은 20개 사례 40개 면 모두 > 10(최소 14.10 N4 `Sash_11` back, N1 은 30.97·31.75 로 통과).
    미닫이 `All` 은 열림 프레임이 닫힘과 비슷하고(N3 open 11.92·back 6.79) 여는 중 프레임(41.13·24.94)으로 판정된다.
    `GameUserSettings.ini`·`DefaultEngine.ini` 해시는 실행 전후 같다. 판정 실패 3건(종료 코드 2), 모두 문 제자리 복귀다:
    - D1 `All` back 2.60, D1 `LeafL` back 2.82, D3 `LeafR` open 2.56 > 2. 첫 실행의 D1 back(2.54)과 같은 Lumen 밝기 지연으로
      보고 기준(2/255)은 바꾸지 않았다. 나머지 문 사례의 복귀 차이는 0.59~2.00 이다.
  - IFC 이름·동시 녹화·자세 판정·가운데 회전 실행(2026-11-29, 같은 조건, 시퀀스 22개, `lb.py dt-space all` → `bench --variants sp50
    --resolutions 1920x1080` → `bench-seq` → `record`):
    - bench-seq 22개 모두 통과(13 분 8 초, 대상 없음 0). 여닫이 구간 38.5~58.5 FPS. 회전 구간 평균 FPS R01 수평 42.7·위 50.5·
      아래 38.2, R02 44.6·52.5·39.9. bench 1판의 회전 0.5 s 묶음 최솟값은 R01 29.5·38.8·24.8, R02 42.6·44.4·28.5 다
      (아래 바퀴가 가장 무겁다).
    - record 22개 모두 판정 통과(종료 코드 0, 24 분 4 초). 여닫이 시퀀스는 두 카메라라 48~72 s 씩, 회전 169~180 s 다.
      카메라마다 PNG 300장(회전 2610장), 색 점 0, 40개 면 모두 전체 보임, 움직임 최소 14.1(N4 `Top_Left` push).
    - 자세: 20개 사례 모두 복귀 0 cm·0°, 열림은 문 90°, 미닫이 90 cm, N1·N2 위걸이 25°, N2 옆열림 30°, 사례가 아닌 부품 0.
      화소 복귀 참고값은 0.54~2.48(D3 `Right` pull 2.48 은 옛 기준이면 실패였다).
    - 합성 20개 모두 3840×1080·300장·10.0 s(합성 36.5 s), 회전 영상 2개 1920×1080·2610장·87.0 s.
    - 대표 프레임 확인: push 화면에서 `D1_Left` 는 왼쪽 문짝, `N3_Top_Right`·`N2_Top_Right` 는 실내에서 본 오른쪽 칸이 열리고,
      pull 은 같은 순간을 반대쪽에서 보인다. 회전은 90° 마다 다른 벽이 보이고 34 s 에 시작 방향으로 돌아온다.
    - 나빠진 점: 여닫이 녹화 시간이 카메라 수만큼 늘었다(시퀀스당 약 50 s, 예전 한 카메라 17 s 영상). 회전 아래 바퀴 최소
      FPS 가 24.8(R01)로 옛 회전 구간보다 낮다(원인은 아직 보지 않았다).
    - `GameUserSettings.ini`·`DefaultEngine.ini` 해시는 실행 전후 같다.
- 아래 측정 기록(2026-11-28~29)은 옛 회전 시퀀스(촬영 시점에서 좌우 90° 회전·올려다보기, 31 s) 결과다. 지금 시퀀스는
  방 가운데 360° 세 바퀴(87 s)라 구간 이름·값을 그대로 비교하지 않는다.
- 멈춘 직후 FPS 저하(2026-11-28 확인): 멈춘 뒤 6 s 동안 0.5 s 묶음 FPS 가 평평하다(회복 없음). 커지는 것은 Lights 패스이고
  회전하는 동안 늘어 멈춘 방향에서 그대로다. 다시 계산하는 비용이 아니라 멈춘 시선 방향의 조명 영향 범위 차이다.
- 기본 내부 해상도: 1080p 창은 엔진 기본(디스플레이 해상도 기준)으로 약 75 % 로 그리고 720p 는 100 % 로 그린다
  (기본 패스 GPU 시간으로 추정). 그래서 1080p 에서 `r.ScreenPercentage 75` 는 바뀌는 게 없다.
- 내부 해상도 100~30 % 측정(2026-11-28, 780M, dt-space, `bench` 기본 설정 36번 실행, 오류 0). FPS 는 고정 카메라
  두 대(정면·올려다보기) 평균, 저하율은 sp100 첫 실행 대비 1-SSIM(정지 화질 기준), 노이즈 바닥은 sp100 두 번째 실행.

  | 방 · 해상도 | sp100 FPS | 노이즈 바닥 | 가성비 판(저하율 ≤ 바닥 + 1 %p) | FPS(증가) | 저하율 |
  |---|---|---|---|---|---|
  | R01 · 1920×1080 | 17.0 | 0.28 % | sp50 | 45.8(+169 %) | 1.23 % |
  | R01 · 1280×720 | 34.2 | 0.41 % | sp60 | 67.1(+97 %) | 1.04 % |
  | R02 · 1920×1080 | 19.0 | 0.38 % | sp40 | 61.1(+221 %) | 1.37 % |
  | R02 · 1280×720 | 38.2 | 0.51 % | sp50 | 82.6(+116 %) | 1.35 % |

  - FPS 는 배율을 낮출수록 고르게 오르고(1080p R01: 17.0 → sp70 29.6 → sp50 45.8 → sp30 70.5), 저하율은 sp90 에서
    0.7~0.9 % 로 한 번 뛴 뒤(TSR 재구성으로 생기는 차이) sp60 까지 1 % 안팎에 머물다 sp40 아래에서 빨리 커진다.
    비교 이미지에서도 sp30 은 벽 모서리가 거칠게 보인다.
  - 기본 패스(BasePass·NaniteBasePass) GPU 시간은 모든 방·해상도에서 배율에 따라 줄었다(배율 적용 확인).
    TSR 패스는 sp50 아래에서 평평해(출력 해상도 몫) 720p R02 에서 sp50 1.78 → sp40 1.89 ms 역전 경고가 하나 났다.
  - 1080p 의 sp100 은 엔진 기본(약 75 %)보다 무겁다: 지난 `current` 측정의 R01 정면 23.7 FPS 대 이번 sp100 14.2 FPS.
- 품질 설정 판(1부, 2026-11-28, 1080p, 게임 모드, 블러 켬·기본 배율 기준): FPS 는 고정 카메라 두 대 평균, 저하율은
  sp100(Epic) 대비 1-SSIM, 노이즈 바닥 R01 0.28 %·R02 0.38 %. 확장성 그룹 명령(`sg.*`)이 아니라 그 단계의 개별 cvar 로 준다.

  | 판 | 줄어든 패스(R01 정면) | FPS 변화(sp100 위) R01 / R02 | 저하율 R01 / R02 |
  |---|---|---|---|
  | smrt4(그림자 광선 8→4) | Lights 46.4 → 41.9 ms | +4 % / +3 % | 0.50 / 0.74 % |
  | shadow2(그림자 High 값) | Lights → 40.6 ms | +6 % / +4 % | 0.56 / 0.64 % |
  | lrefl2(반사 High 값) | Lumen 반사 1.5 → 1.3 ms | +1 % / 0 % | 0.41 / 0.51 % |
  | tsr100(TSR 기록 200 → 100 %) | TSR 5.6 → 3.5 ms | +4 % / +5 % | 0.93 / 0.83 % |
  | megalights | Lights 46 → 0.7, MegaLights 19.6 ms 새로 | +43 % / +29 % | 1.07 / 1.02 % |
  | sp60+shadow2+lrefl2 | — | sp60 대비 +3 % / +4 % | 0.95 / 1.10 %(sp60 0.94 / 1.03 %) |

  - 내부 해상도가 가장 효율적이다. tsr100·megalights 는 같은 FPS 를 내부 해상도로 얻는 쪽이 화질이 낫다(megalights 24 FPS·
    1.07 % 대 sp70 29.6 FPS·0.83 %). sp60 위의 megalights 는 고정 비용 때문에 FPS 가 거의 늘지 않는다.
  - shadow2·lrefl2 는 화질 차이가 노이즈 안이면서 FPS 를 3~4 % 더 번다. 기본값에는 넣지 않았다.
- 움직일 때 화질(2부, 1080p, 게임 모드 Movie Render Queue 30 fps, sp30~sp100 과 sp100 반복, 18판 × 930장, 색 점 0개):
  저하율은 같은 시각 sp100 프레임 대비 1-SSIM(%), 회전 FPS 는 1부 게임 모드 회전 구간 값이다.

  | 방·시선 | 정지 sp50 / sp60 | 회전 | 멈춘 직후 | 회전 FPS | 노이즈 바닥 |
  |---|---|---|---|---|---|
  | R01 정면 | 0.93 / 0.68 | 0.30 / 0.24 | 0.30 / 0.26 | 36.2 / 28.4 | 0.04~0.10 |
  | R01 올려다봄 | 0.46 / 0.40 | 0.21 / 0.19 | 0.37 / 0.34 | 42.3 / 32.8 | 0.06~0.13 |
  | R02 정면 | 1.05 / 0.82 | 0.41 / 0.32 | 0.40 / 0.35 | 41.3 / 33.2 | 0.04~0.11 |
  | R02 올려다봄 | 0.46 / 0.42 | 0.22 / 0.20 | 0.36 / 0.34 | 44.1 / 35.2 | 0.06~0.14 |

  - 회전 중 저하율은 정지의 약 1/3 이고 sp50 과 sp60 의 차이는 0.02~0.09 %p 다(블러가 해상도 차이를 가림). 멈춘 뒤 6 s 동안
    다시 나빠지지 않는다. 차이가 가장 큰 곳은 정면 정지(0.23~0.25 %p)다.
  - MRQ 는 모든 판을 고정 30 fps 로 그리므로 같은 시간 간격 기준 비교다. 정지 저하율(R01 sp50 0.93 %)은 1부 스크린샷 값(1.23 %)과
    캡처 경로가 달라 섞어 쓰지 않는다.
- 모션 블러 FPS(1080p sp50, 게임 모드, 블러 켬 대조 1판 대 끔 2판 평균): 회전 구간 12곳 모두 올랐다(+1~3.6 %, GPU 0.2~1.1 ms).

  | 구간 | R01 켬 → 끔 | R02 켬 → 끔 |
  |---|---|---|
  | 정면 정지 | 38.9 → 40.2(+3.3 %) | 43.7 → 44.3(+1.3 %) |
  | 정면 회전 | 36.0 → 37.3(+3.6 %) | 41.6 → 42.5(+2.2 %) |
  | 정면 멈춘 뒤 | 40.4 → 41.1(+1.7 %) | 40.2 → 40.9(+1.6 %) |
  | 올려다봄 정지 | 42.5 → 42.9(+0.8 %) | 48.0 → 49.1(+2.3 %) |
  | 올려다봄 회전 | 41.9 → 42.6(+1.7 %) | 44.3 → 45.6(+2.9 %) |
  | 고정 카메라 2대 | 차이 없음(±1 %) | 차이 없음(±1 %) |

  - 블러 끔 두 번끼리 차이는 0.2~1.5 % 라 효과는 측정 흔들림보다 조금 큰 수준이다. 블러를 끄면 회전 중 창틀·문틀이 번지지 않는
    대신 sp50 의 계단이 조금 보인다. 40 fps 근처에서는 회전이 조금 끊겨 보일 수 있다.
- **렌더 설정 결정(2026-11-28):** `DefaultEngine.ini` `[SystemSettings]` 에 `r.ScreenPercentage=50`·`r.MotionBlurQuality=0`.
  `check` 가 두 값을 확인한다.
  - 1080p 회전 FPS 가 sp60 보다 25~29 % 높고 움직일 때 화질 차이는 노이즈 수준이다. 둘러보는 용도라 회전 중에도 또렷한 편을 골랐다.
  - 720p 가성비 판은 sp60 이었지만(위 표) 이 설정은 모든 해상도에 50 % 를 건다. 해상도별로 바꾸려면 게임 쪽 설정이 필요하다.
  - **판 의미 변화:** 이날부터 `spNN` 판은 `r.ScreenPercentage` 만 덮으므로 모두 블러 끔 상태로 잰다. 이름 있는 판(`current`·`nomb`·
    `tsr100` 등)은 배율을 덮지 않아 50 % 로 잰다. 위의 1부 표·내부 해상도 표는 블러 켬·기본 배율 기준이다.
    같은 조건의 기준은 1부 `sp50+nomb` 회전 FPS: R01 정면 37.3·올려다봄 42.6, R02 42.5·45.6.
- PLA 전환 전후(2026-11-29, 1080p sp50·블러 끔, 각 1판): 회전 시퀀스 구간 14곳 중 12곳이 올랐다(+0.7~4.1 %),
  R02 정면 정지·회전은 −1.1·−0.9 %. 고정 카메라 4대는 모두 내렸다(−0.8~−3.6 %, R02 정면 43.9 → 42.3). 회전 FPS 는 R01 정면
  36.9 → 37.4·올려다봄 41.7 → 43.4, R02 42.8 → 42.4·44.8 → 45.4 로, 1부 `sp50+nomb`(37.3·42.6·42.5·45.6)와 같은 수준이다.
  한 판씩이라 판끼리 흔들림(블러 끔 2판 0.2~1.5 %)보다 큰 차이인지는 가리지 못했다.
- 옛 무비 캡처(`-MovieSceneCaptureType`, 고정 시간 간격)의 분홍·초록 색 점은 캡처 경로 문제다. 같은 장면의 실시간 사진 129장은
  모두 0개였고, 무비 캡처는 정지 127~353개·회전 1만 6천~6만 개였다(블러·TSR 이 크게 번지게 함). 같은 시퀀스를 Movie Render
  Queue 로 렌더하면 블러·TSR 을 켠 채 0개다.
  - 게임 모드 MRQ 사용법: `UnrealEditor-Cmd <uproject> <맵> -game -RenderOffscreen -unattended -ResX=1920 -ResY=1080 -ForceRes
    -EnablePlugins=MovieRenderPipeline -LevelSequence=<시퀀스> -MoviePipelineLocalExecutorClass=…`. 실행 중
    `Saved/Config/*/GameUserSettings.ini` 를 백업했다가 되돌린다. 모든 프레임을 그리므로 끝나면 필요한 프레임만 남긴다.
- `ghost` 진단: 수평 이동과 올려다본 채 좌우 회전을 찍어 멈춘 직후·수렴 뒤 차이, 올려다본 천장 휘도, 얼룩 지표를 낸다.
  판끼리 Lumen 상태가 남으므로(천장 숨김 뒤 햇빛 든 상태가 600 프레임 넘게 남았다) 판 비교는 `--ghost-variants` 로 판마다
  따로 실행한다. 프레임 시간(`frame_ms`)은 에디터 틱 간격이라 FPS 상한에 걸려 렌더 비용 비교에 쓸 수 없다.
