# 현실 공간에서 레벨까지 (C4 컨테이너)

```mermaid
---
title: 현실 공간에서 레벨까지 (C4 컨테이너)
---
flowchart LR
  user["<b>사용자</b><br/>[Person]<br/>실측·사진 제공"]
  claude["<b>Claude</b><br/>[Person: 에이전트]<br/>도면·디자인 작성"]
  survey["<b>survey/</b><br/>[Container: YAML·사진]<br/>받은 값 그대로"]
  yaml["<b>floorplan.yaml</b><br/>[Container: YAML]<br/>공간 도면"]
  scene["<b>scene·expect.yaml</b><br/>[Container: YAML]<br/>방 설정·검사 기준"]
  shots["<b>결과 사진</b><br/>[Container: PNG·JSON]<br/>build/id/shots"]
  kit["<b>spacekit</b><br/>[Container: Python]<br/>도면 → 부품·배치"]
  bench["<b>benchkit</b><br/>[Container: Python]<br/>벤치 계획·해석"]
  defaults["<b>bench_defaults.yaml</b><br/>[Container: YAML]<br/>벤치 기본값"]
  apt["<b>AutomatedPerfTesting</b><br/>[Container: UE 플러그인]<br/>성능 테스트"]
  run["<b>run_space.py</b><br/>[Container: CLI]<br/>단계 실행"]
  bl["<b>blender_build_parts</b><br/>[Container: Blender 5.2]<br/>부품 모델링"]
  fbx["<b>build/id/</b><br/>[Container: 생성물]<br/>.blend·FBX·결과"]
  ue["<b>pipeline/unreal/</b><br/>[Container: Editor Python]<br/>배치·검사·촬영"]
  content["<b>/Game/Spaces/Id</b><br/>[Container: UE 5.7 에셋]<br/>메시·LI·맵"]
  shared["<b>/Game/Spaces/Shared</b><br/>[Container: UE 5.7 에셋]<br/>공용 재질"]
  mod["<b>Test 모듈</b><br/>[Container: C++]<br/>변경 없음"]
  user -->|수치·사진| claude
  claude -->|기록| survey
  survey -->|근거| claude
  claude -->|작성| yaml
  claude -->|작성| scene
  claude -->|실행| run
  ue -->|촬영| shots
  shots -->|사진과 대조| claude
  run -->|실행| bl
  run -->|실행| ue
  yaml -->|읽기| kit
  scene -->|읽기| kit
  kit -->|부품 목록| bl
  bl -->|저장| fbx
  kit -->|배치 목록| ue
  fbx -->|임포트| ue
  ue -->|저장| content
  ue -->|없으면 만들기| shared
  mod -.->|같은 프로젝트| content
  run -->|벤치| bench
  scene -->|bench 설정| bench
  defaults -->|기본값| bench
  kit -->|방·기둥| bench
  bench -->|계획 JSON| ue
  run -->|게임 실행| apt
  apt -->|CSV·스크린샷| bench
```
