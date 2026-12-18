-- Fixed integer operations, no randomized string hashing or table iteration.
local x, n, mode = tonumber(arg[1]), tonumber(arg[2]), arg[3]
local total = 0
if mode == "table" then
  local t = {}
  for i = 1, 256 do t[i] = i end
  for i = 1, n do
    local j = (x & 255) + 1
    x = (x * 1664525 + t[j] + i) & 0xffffffff
    t[j] = x
    total = (total + x) & 0xffffffff
  end
else
  for i = 1, n do
    x = (x * 1664525 + 1013904223) & 0xffffffff
    if x & 7 == 0 then
      total = total ~ (x >> 4)
    else
      total = (total + (x ~ i)) & 0xffffffff
    end
  end
end
print(x, total)
