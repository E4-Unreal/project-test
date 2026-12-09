#pragma once

#include "CoreMinimal.h"
#include "LevelBuilderManifest.h"

class UStaticMesh;

/**
 * 두 빌더가 함께 쓰는 메시 임포터(내부용).
 * FBX 는 자동 임포트 작업으로 들여오고(결합·원점·단위는 기본 임포트 설정, 지금까지의 Python 임포트와 같음),
 * Nanite·충돌·재질 칸을 설정한 뒤 임포트가 함께 만든 재질·텍스처를 지운다. 증분(건너뛰기)은 하지 않는다.
 */
class FLevelBuilderMeshImporter
{
public:
	/** 이름 → 메시. 실패하면 Result 에 오류를 남기고 false */
	static bool Import(const TArray<FLevelBuilderMeshDesc>& Descs, const FString& MeshDir,
		TMap<FString, TObjectPtr<UStaticMesh>>& OutMeshes, FLevelBuilderResult& Result);

private:
	static bool SetupMesh(UStaticMesh* Mesh, const FLevelBuilderMeshDesc& Desc, FLevelBuilderResult& Result);
	static int32 DeleteLeftovers(const FString& MeshDir, const TSet<FString>& Keep, FLevelBuilderResult& Result);
};
