local FIGURE_TAGS = { "Character", "Enemy", "Summon" }
local OWNER_TAG = "Character"
local OWNER_NAME = "Arctic Zephyr"
local HELD_DESCRIPTION = "Held"
local HELD_SIDE = 0.2
local HELD_FRONT = 0.4
local HELD_HEIGHT = 0.66
local HELD_LEAN = 10
local HELD_PITCH = 90 - HELD_LEAN
local HELD_YAW = -90
local HELD_ROLL = -90
local HELD_TOLERANCE = 0.05
local HEX_REACH = 0.6
local GAP_ABOVE_FIGURE = 0.12
local GAP_ABOVE_SURFACE = 0.18
local SURFACE_SEARCH_LIFT = 0.3
local SURFACE_SEARCH_DEPTH = 50
local RAY_CAST = 1
local SCAN_SECONDS = 0.2
local GLIDE_RATE = 9
local SETTLED_DISTANCE = 0.004
local DRIFT_SPEED = 0.001

local BURST_SECONDS = 1.4

local FLAT_TOP_HEXES = 2
local FULL_TURN_DEGREES = 360
local HEADING = 180
local TURN_EASE_RATE = 7
local TURN_TOP_SPEED = 1080
local TURN_SPEED_RESPONSE = 30
local TURN_REST_DEGREES = 0.5
local DEGREES_PER_SPIN_INDEX = 15
local HEADING_SPIN_INDEX = HEADING / DEGREES_PER_SPIN_INDEX

local CARRY = {
  shards = { rate = 65, speed = 0.25, life = 0.4, opacity = 1 },
  mist = { rate = 0, speed = 0, life = 0, opacity = 0 },
}
local DROP = {
  shards = { rate = 700, speed = 3.4, life = 1.2, opacity = 1 },
  mist = { rate = 240, speed = 3, life = 1.1, opacity = 1 },
}
local COLD_WHITE = { r = 0.68, g = 0.87, b = 1 }
local RESTING_FOG = { rate = 10, playback = 1.5 }
local CARRIED_FOG = { rate = 5, playback = 7 }
local DROP_BURST_SECONDS = 0.16

local RING_SECONDS = 0.5
local RING_POINTS = 48
local RING_START_RADIUS = 0.35
local RING_GROWTH = 1.05
local RING_THICKNESS = 0.05
local RING_SPIKES = 12
local RING_SPIKE_DEPTH = 0.12
local PALE_ICE = { 0.8, 0.95, 1 }

local restingHeight = nil
local nextScanTime = 0
local nextSettleTime = 0
local turn = { remaining = 0, speed = 0 }
local landing = nil
local carriedHex = nil
local nextOwnerCheckTime = 0
local heldAt = nil
local heldPose = nil
local isRising = false

local function isUnder(bounds, position)
  local reachX = math.max(HEX_REACH, bounds.size.x / 2)
  local reachZ = math.max(HEX_REACH, bounds.size.z / 2)
  return math.abs(bounds.center.x - position.x) <= reachX and math.abs(bounds.center.z - position.z) <= reachZ
end

local function isOwner(figure)
  return figure.hasTag(OWNER_TAG) and figure.getName() == OWNER_NAME
end

local function findOwner()
  for _, figure in ipairs(getObjectsWithTag(OWNER_TAG)) do
    if isOwner(figure) then return figure end
  end
end

local function figureTop(figure, position)
  if figure.held_by_color or isOwner(figure) then return nil end
  if not isUnder(figure.getBounds(), position) then return nil end
  local visible = figure.getVisualBoundsNormalized()
  return visible.center.y + visible.size.y / 2
end

local function highestFigureTop(position)
  local highest = nil
  for _, tag in ipairs(FIGURE_TAGS) do
    for _, figure in ipairs(getObjectsWithTag(tag)) do
      local top = figureTop(figure, position)
      if top and top > (highest or -math.huge) then highest = top end
    end
  end
  return highest
end

local function isFigure(object)
  for _, tag in ipairs(FIGURE_TAGS) do
    if object.hasTag(tag) then return true end
  end
  return false
end

local function surfaceHeight(position)
  local hits = Physics.cast({
    type = RAY_CAST,
    origin = { position.x, position.y + SURFACE_SEARCH_LIFT, position.z },
    direction = { 0, -1, 0 },
    max_distance = SURFACE_SEARCH_DEPTH,
  })
  for _, hit in ipairs(hits) do
    local object = hit.hit_object
    if object ~= self and not object.held_by_color and not isFigure(object) then return hit.point.y end
  end
  return position.y - GAP_ABOVE_SURFACE
end

local function findRestingHeight(position)
  local top = highestFigureTop(position)
  if top then return top + GAP_ABOVE_FIGURE end
  return surfaceHeight(position) + GAP_ABOVE_SURFACE
end

local function stopDrifting()
  if self.getVelocity():magnitude() > DRIFT_SPEED then self.setVelocity({ 0, 0, 0 }) end
  if self.getAngularVelocity():magnitude() > DRIFT_SPEED then self.setAngularVelocity({ 0, 0, 0 }) end
end

local function hover()
  local position = self.getPosition()
  if Time.time >= nextScanTime then
    nextScanTime = Time.time + SCAN_SECONDS
    restingHeight = findRestingHeight(position)
  end
  stopDrifting()
  local distance = restingHeight - position.y
  if math.abs(distance) < SETTLED_DISTANCE then return end
  position.y = position.y + distance * math.min(1, GLIDE_RATE * Time.delta_time)
  self.setPosition(position)
end

local function particleSystems()
  local systems = {}
  for _, component in ipairs(self.getComponentsInChildren()) do
    if component.name == "ParticleSystem" then systems[component.game_object.name] = component end
  end
  return systems
end

local function emit(particles, stream, strength)
  if not particles then return end
  particles.set("startSpeed", stream.speed)
  particles.set("startLifetime", stream.life)
  particles.set("startColor", Color(COLD_WHITE.r, COLD_WHITE.g, COLD_WHITE.b, stream.opacity))
  particles.set("emissionRate", stream.rate * strength)
end

local function throwFrost(frost, strength)
  local systems = particleSystems()
  emit(systems["rimearc-shards"], frost.shards, strength)
  emit(systems["rimearc-mist"], frost.mist, strength)
end

local function releaseFog(pace)
  local fog = particleSystems()["rimearc-fog"]
  if not fog then return end
  fog.set("emissionRate", pace.rate)
  fog.set("playbackSpeed", pace.playback)
end

local function throwFrostWhileTurning()
  throwFrost(CARRY, turn.speed / TURN_TOP_SPEED)
end

local function startTurn()
  if turn.remaining <= FULL_TURN_DEGREES / 2 then turn.remaining = turn.remaining + FULL_TURN_DEGREES end
end

local function endTurn()
  turn = { remaining = 0, speed = 0 }
  self.setRotation({ 0, HEADING, 0 })
  throwFrost(CARRY, 0)
end

local function advanceTurn()
  local wantedSpeed = math.min(TURN_TOP_SPEED, turn.remaining * TURN_EASE_RATE)
  turn.speed = turn.speed + (wantedSpeed - turn.speed) * math.min(1, TURN_SPEED_RESPONSE * Time.delta_time)
  turn.remaining = math.max(0, turn.remaining - turn.speed * Time.delta_time)
  self.setRotation({ 0, HEADING - turn.remaining, 0 })
end

local function zigzagPoint(radius, angle)
  local reach = radius + RING_SPIKE_DEPTH * math.sin(RING_SPIKES * angle)
  return { reach * math.cos(angle), 0, reach * math.sin(angle) }
end

local function drawWindRing(age)
  local radius = RING_START_RADIUS + RING_GROWTH * (1 - (1 - age) ^ 2)
  local points = {}
  for step = 0, RING_POINTS do
    points[step + 1] = zigzagPoint(radius, 2 * math.pi * step / RING_POINTS)
  end
  local thickness = RING_THICKNESS * (1 - age)
  self.setVectorLines({ { points = points, color = PALE_ICE, thickness = thickness, rotation = { 0, 0, 0 } } })
end

local function animateWindRing(elapsed)
  if elapsed < RING_SECONDS then
    drawWindRing(elapsed / RING_SECONDS)
  else
    self.setVectorLines({})
  end
end

local function startLanding()
  startTurn()
  landing = { startTime = Time.time }
end

local function finishLanding()
  if not landing then return end
  endTurn()
  self.setVectorLines({})
  releaseFog(RESTING_FOG)
  landing = nil
end

local function animateLanding()
  local elapsed = Time.time - landing.startTime
  if elapsed >= BURST_SECONDS then
    finishLanding()
    return
  end
  advanceTurn()
  animateWindRing(elapsed)
  if elapsed < DROP_BURST_SECONDS then
    throwFrost(DROP, 1)
  else
    throwFrostWhileTurning()
  end
end

local function spinInPlace()
  if heldAt then return end
  finishLanding()
  startLanding()
end

local function sharesHex(figure, position)
  local place = figure.getPosition()
  local across, along = place.x - position.x, place.z - position.z
  return math.sqrt(across * across + along * along) < Grid.sizeX / 2
end

local function isPutDown(figure)
  return not figure.held_by_color and not figure.isSmoothMoving()
end

local function heldPosition(figure)
  local place, facing = figure.getPosition(), math.rad(figure.getRotation().y)
  local frontX, frontZ = math.sin(facing), math.cos(facing)
  return Vector(
    place.x + frontX * HELD_FRONT + frontZ * HELD_SIDE,
    surfaceHeight(place) + HELD_HEIGHT,
    place.z + frontZ * HELD_FRONT - frontX * HELD_SIDE
  )
end

local function heldRotation(figure)
  return Vector(HELD_PITCH, figure.getRotation().y + HELD_YAW, HELD_ROLL)
end

local function isPosedLike(position, rotation)
  if not heldPose then return false end
  return heldPose.position:distance(position) < HELD_TOLERANCE and heldPose.rotation:distance(rotation) < TURN_REST_DEGREES
end

local function beHeldBy(figure)
  heldAt = figure.getPosition()
  local position, rotation = heldPosition(figure), heldRotation(figure)
  if isPosedLike(position, rotation) then return end
  finishLanding()
  heldPose = { position = position, rotation = rotation }
  self.setDescription(HELD_DESCRIPTION)
  self.setPositionSmooth(position, false, true)
  self.setRotationSmooth(rotation, false, true)
end

local function stayHeld()
  stopDrifting()
  local isInPlace = self.getPosition():distance(heldPose.position) < SETTLED_DISTANCE
  local isStanding = math.abs(self.getRotation().x - HELD_PITCH) < TURN_REST_DEGREES
  if isInPlace and isStanding then return end
  self.setPosition(heldPose.position)
  self.setRotation(heldPose.rotation)
end

local function stopBeingHeld()
  heldAt = nil
  heldPose = nil
  self.setDescription("")
end

local function riseFrom(place)
  isRising = true
  stopBeingHeld()
  self.setPositionSmooth({ place.x, findRestingHeight(place), place.z }, false, true)
  self.setRotationSmooth({ 0, HEADING, 0 }, false, true)
end

local function checkOwner()
  if Time.time < nextOwnerCheckTime then return end
  nextOwnerCheckTime = Time.time + SCAN_SECONDS
  local owner = findOwner()
  local isTogether = owner and sharesHex(owner, heldAt or self.getPosition())
  if isTogether and isPutDown(owner) then
    beHeldBy(owner)
  elseif heldAt and not isTogether then
    riseFrom(heldAt)
  end
end

local function passThroughObjects()
  local collider = self.getComponent("MeshCollider")
  if collider and not collider.get("isTrigger") then collider.set("isTrigger", true) end
end

local function keepSettled()
  if Time.time < nextSettleTime then return end
  nextSettleTime = Time.time + SCAN_SECONDS
  passThroughObjects()
  if not landing then releaseFog(RESTING_FOG) end
end

local function hexUnder(position)
  local across, along = position.x, position.z
  if Grid.type == FLAT_TOP_HEXES then across, along = along, across end
  local size = Grid.sizeX / 2
  local column = (across * math.sqrt(3) - along) / 3 / size
  local row = along * 2 / 3 / size
  local nearestColumn, nearestRow = math.floor(column + 0.5), math.floor(row + 0.5)
  local columnRest, rowRest = column - nearestColumn, row - nearestRow
  if math.abs(columnRest) >= math.abs(rowRest) then
    return math.floor(nearestColumn + columnRest + rowRest / 2 + 0.5) .. "," .. nearestRow
  end
  return nearestColumn .. "," .. math.floor(nearestRow + rowRest + columnRest / 2 + 0.5)
end

local function turnOnEnteringHex()
  local hex = hexUnder(self.getPosition())
  if hex == carriedHex then return end
  carriedHex = hex
  startTurn()
end

local function animateCarry()
  self.held_spin_index = HEADING_SPIN_INDEX
  turnOnEnteringHex()
  if turn.remaining > TURN_REST_DEGREES then
    advanceTurn()
    throwFrostWhileTurning()
  elseif turn.speed > 0 then
    endTurn()
  end
end

local function centerOnPointer()
  self.held_position_offset = { 0, self.held_position_offset.y, 0 }
end

local function animateRest()
  if isRising then
    isRising = false
    startLanding()
  end
  hover()
  if landing then animateLanding() end
end

function onUpdate()
  if self.held_by_color then
    if carriedHex then animateCarry() end
    return
  end
  keepSettled()
  if self.getLock() or self.isSmoothMoving() then return end
  checkOwner()
  if self.isSmoothMoving() then return end
  if heldAt then stayHeld() else animateRest() end
end

function onPickUp()
  centerOnPointer()
  finishLanding()
  stopBeingHeld()
  isRising = false
  self.setRotation({ 0, HEADING, 0 })
  releaseFog(CARRIED_FOG)
  carriedHex = hexUnder(self.getPosition())
end

function onDrop()
  nextScanTime = 0
  nextOwnerCheckTime = 0
  carriedHex = nil
  startLanding()
end

function onLoad()
  self.use_gravity = false
  self.addContextMenuItem("Frost spin", spinInPlace)
end
