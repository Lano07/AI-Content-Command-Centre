import { describe, expect, it } from "vitest";
import type { CharacterVersionOut } from "../api/types.gen";
import { poseLines, versionView } from "../pages/CharactersPage";
import { voiceLabel } from "./Characters";

describe("characters", () => {
  it("names a Kokoro voice in words", () => {
    expect(voiceLabel("af_bella", 1)).toBe("American female (af_bella), speed 1");
    expect(voiceLabel("bm_george", 1.1)).toBe("British male (bm_george), speed 1.1");
  });

  it("reads poses one per line", () => {
    expect(poseLines(" standing \n\n waving\nsurprised ")).toEqual(["standing", "waving", "surprised"]);
  });

  it("shows relationships by name", () => {
    const version = {
      description: "a blue robot",
      personality: "kind",
      palette: [{ name: "sky blue", hex: "#5DADE2" }],
      voice: { voice: "af_bella", speed: 1 },
      relationships: [{ character_id: "chr_mo", relation: "best friend" }],
      poses: [{ name: "waving", asset_id: "ast_1", content_url: "/api/assets/ast_1/content" }],
      notes: "",
    } as unknown as CharacterVersionOut;
    const view = versionView(version, new Map([["chr_mo", "Mo"]]));
    expect(view.relationships).toEqual([{ name: "Mo", relation: "best friend" }]);
    expect(view.poses).toEqual([{ name: "waving", assetId: "ast_1" }]);
  });
});
