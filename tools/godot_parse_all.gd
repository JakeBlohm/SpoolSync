extends SceneTree
## Manager-owned (check.sh). Compiles EVERY .gd under res://scripts so a parse error in a
## script that nothing loads yet still fails the check. Prints PARSE_ALL_OK n=<count>.

var _bad: int = 0
var _count: int = 0


var _done: bool = false


func _process(_delta: float) -> bool:
	# Wait one frame so the project autoloads (GameState, ...) exist for the compiler.
	if _done:
		return false
	_done = true
	_scan("res://scripts")
	if _bad == 0 and _count > 0:
		print("PARSE_ALL_OK n=%d" % _count)
	else:
		print("PARSE_FAIL bad=%d n=%d" % [_bad, _count])
	quit(1 if _bad > 0 else 0)
	return false


func _scan(dir_path: String) -> void:
	for sub in DirAccess.get_directories_at(dir_path):
		_scan(dir_path + "/" + sub)
	for f in DirAccess.get_files_at(dir_path):
		if not f.ends_with(".gd"):
			continue
		_count += 1
		var path := dir_path + "/" + f
		var s: Script = ResourceLoader.load(path, "", ResourceLoader.CACHE_MODE_IGNORE)
		if s == null or not s.can_instantiate():
			_bad += 1
			print("PARSE_FAIL ", path)
