local REPO_URL = "https://raw.githubusercontent.com/kiltev/zephyr/8d17d7aaf11456457a6314f314cfdc30b1c7453a/"
local MODEL_URL = REPO_URL .. "resources/rimearc/model.obj"
local TEXTURE_URL = REPO_URL .. "resources/rimearc/texture.png"
local NORMAL_MAP_URL = REPO_URL .. "resources/rimearc/normal.png"
local HITBOX_URL = REPO_URL .. "resources/rimearc/hitbox.obj"
local PARTICLE_URLS = {
  REPO_URL .. "resources/rimearc/fog.unity3d",
  REPO_URL .. "resources/rimearc/mist.unity3d",
  REPO_URL .. "resources/rimearc/shards.unity3d",
}
local RIMEARC_SCRIPT_URL = REPO_URL .. "scripts/rimearc_token.lua"
local FLAT_TOKEN_URL = REPO_URL .. "resources/icons/rimearc.png"

local CLASS_NAME = "Arctic Zephyr"
local RIMEARC_NAME = "Rimearc"
local MODEL_SCALE = { scaleX = 1, scaleY = 1, scaleZ = 1 }
local FLAT_TOKEN_SCALE = { scaleX = 0.375, scaleY = 1, scaleZ = 0.375 }
local LIE_FLAT_SCRIPT = "function onStateChange() self.setRotation({ 0, 180, 0 }) end"
local PLASTIC_MATERIAL = 0
local WOOD_MATERIAL = 1
local SLOT_ABOVE_STANDEE = { 0.394, 2, -0.934 }

local REGISTER_DELAY_SECONDS = 0.5
local HTTP_OK = 200

local spawnClassAttachments = onCharacterLoad

local function findPlayerMat(playerNumber)
  for _, object in ipairs(getObjectsWithTag("Owner " .. playerNumber)) do
    if object.hasTag("Player Mat") then
      return object
    end
  end
  return nil
end

local function rimearcTag(playerNumber)
  return "Attached|" .. CLASS_NAME .. "|" .. playerNumber .. "|" .. RIMEARC_NAME
end

local function hasFlatSide(rimearc)
  return #(rimearc.getStates() or {}) > 0
end

local function isRimearcOnTable(tag)
  for _, rimearc in ipairs(getObjectsWithTag(tag)) do
    if hasFlatSide(rimearc) then
      return true
    end
  end
  return false
end

local function removeClassTokens(tag)
  for _, token in ipairs(getObjectsWithTag(tag)) do
    token.destruct()
  end
end

local function flatTokenData(tag)
  return {
    Name = "Custom_Token",
    Nickname = RIMEARC_NAME,
    Tags = { tag },
    Transform = FLAT_TOKEN_SCALE,
    LuaScript = LIE_FLAT_SCRIPT,
    CustomImage = {
      ImageURL = FLAT_TOKEN_URL,
      ImageSecondaryURL = FLAT_TOKEN_URL,
      CustomToken = { Thickness = 0.115, MergeDistancePixels = 5, StandUp = false, Stackable = false },
    },
  }
end

local function particleData()
  local particles = {}
  for index, url in ipairs(PARTICLE_URLS) do
    particles[index] = {
      Name = "Custom_Assetbundle",
      Transform = MODEL_SCALE,
      CustomAssetbundle = { AssetbundleURL = url, MaterialIndex = PLASTIC_MATERIAL },
    }
  end
  return particles
end

local function meshData()
  return {
    MeshURL = MODEL_URL,
    DiffuseURL = TEXTURE_URL,
    NormalURL = NORMAL_MAP_URL,
    ColliderURL = HITBOX_URL,
    Convex = true,
    MaterialIndex = WOOD_MATERIAL,
    CastShadows = true,
  }
end

local function rimearcData(tag, rimearcScript)
  return {
    Name = "Custom_Model",
    Nickname = RIMEARC_NAME,
    Tags = { tag },
    Transform = MODEL_SCALE,
    LuaScript = rimearcScript,
    CustomMesh = meshData(),
    ChildObjects = particleData(),
    States = { ["2"] = flatTokenData(tag) },
  }
end

local function replaceClassToken(mat, tag, rimearcScript)
  if isRimearcOnTable(tag) then
    return
  end
  removeClassTokens(tag)
  spawnObjectData({
    data = rimearcData(tag, rimearcScript),
    position = mat.positionToWorld(SLOT_ABOVE_STANDEE),
    rotation = { 0, mat.getRotation().y, 0 },
  })
end

local function spawnRimearc(playerNumber)
  local mat = findPlayerMat(playerNumber)
  if not mat then
    return
  end
  WebRequest.get(RIMEARC_SCRIPT_URL, function(request)
    if request.is_error or request.response_code ~= HTTP_OK then
      print("Could not download the Rimearc script, so the class keeps its flat token")
      return
    end
    replaceClassToken(mat, rimearcTag(playerNumber), request.text)
  end)
end

function onCharacterLoad(character, playerNumber, ...)
  if spawnClassAttachments then
    spawnClassAttachments(character, playerNumber, ...)
  end
  if character.class == CLASS_NAME then
    spawnRimearc(playerNumber)
  end
end

function __callExtension(request)
  return _G[request.event](table.unpack(request.parameters))
end

function onLoad()
  Wait.time(function()
    Global.call("__registerExtensions", { __caller = self.getGUID() })
  end, REGISTER_DELAY_SECONDS)
end
