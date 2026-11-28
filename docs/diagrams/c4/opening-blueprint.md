# 문·창 BP 컴포넌트 구성 (C4 컴포넌트)

```mermaid
---
title: 문·창 BP 컴포넌트 구성 (C4 컴포넌트)
---
flowchart TB
  bp["<b>BP_Id_Door_1600x2100</b><br/>[Component: Blueprint]<br/>부모: 설정(기본 Actor)"]
  root["<b>Root</b><br/>[Component: Scene]<br/>개구부 원점"]
  frame["<b>Frame</b><br/>[Component: StaticMesh]<br/>Static·complex 충돌"]
  ll["<b>LeafL</b><br/>[Component: StaticMesh]<br/>원점=경첩·Movable"]
  gl["<b>LeafL_Glass</b><br/>[Component: StaticMesh]<br/>Nanite 아님"]
  lr["<b>LeafR</b><br/>[Component: StaticMesh]<br/>원점=경첩·Movable"]
  oc["<b>Opening</b><br/>[Component: OpeningComponent]<br/>L -90°·R +90°"]
  wbp["<b>BP_Id_Window_N2</b><br/>[Component: Blueprint]<br/>부모: 설정(기본 Actor)"]
  wf["<b>Frame</b><br/>[Component: StaticMesh]<br/>고정 칸 유리 포함"]
  ws["<b>Sash_00·01·11</b><br/>[Component: StaticMesh]<br/>원점=경첩·Movable"]
  wc["<b>Opening</b><br/>[Component: OpeningComponent]<br/>위걸이 25°·옆열림 30°"]
  bp --> root
  root --> frame
  root --> ll
  root --> lr
  ll --> gl
  bp --> oc
  oc -.->|이름으로 찾음| ll
  oc -.->|이름으로 찾음| lr
  wbp --> wf
  wbp --> ws
  wbp --> wc
  wc -.->|이름으로 찾음| ws
```
