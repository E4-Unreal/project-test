using UnrealBuildTool;

public class LevelBuilderEditor : ModuleRules
{
	public LevelBuilderEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core",
			"CoreUObject",
			"Engine",
			"DeveloperSettings",
			"LevelBuilderRuntime"
		});

		PrivateDependencyModuleNames.AddRange(new string[]
		{
			"AssetRegistry",
			"AssetTools",
			"Json",
			"JsonUtilities",
			"PhysicsCore",
			"StaticMeshEditor",
			"UnrealEd",
			"LevelBuilderTestTools",
			"ImageWrapper",
			"LevelSequence",
			"MovieScene",
			"MovieRenderPipelineCore",
			"MovieRenderPipelineRenderPasses",
			"ToolMenus",
			"Slate",
			"SlateCore"
		});
	}
}
