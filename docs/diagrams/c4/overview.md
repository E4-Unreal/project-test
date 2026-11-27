# 도면에서 레벨까지 (C4 컨테이너)

```mermaid
---
title: 도면에서 레벨까지 (C4 컨테이너)
---
flowchart LR
  user["<b>사용자</b><br/>[Person]<br/>도면·사진 제공"]
  yaml["<b>dt-space.yaml</b><br/>[Container: YAML]<br/>도면 원본"]
  bl["<b>build_models.py</b><br/>[Container: Blender 5.2]<br/>부품 모델링"]
  fbx["<b>.blend·FBX</b><br/>[Container: SourceArt]<br/>모델링 파일"]
  ue["<b>레벨 스크립트</b><br/>[Container: Editor Python]<br/>임포트·배치·LI·PLA"]
  content["<b>/Game/DTSpace</b><br/>[Container: UE 5.7 에셋]<br/>메시·LI·PLA·맵"]
  mod["<b>Test 모듈</b><br/>[Container: C++]<br/>변경 없음"]
  user -->|도면 작성| yaml
  yaml -->|읽기| bl
  bl -->|저장| fbx
  yaml -->|읽기| ue
  fbx -->|임포트| ue
  ue -->|저장| content
  mod -.->|같은 프로젝트| content
```
