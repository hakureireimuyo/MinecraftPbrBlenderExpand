"""Game-owned v2 roster, SQLAR originals and checked, transactional publication."""
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..domain import channels, models
from . import db

_TABLES = {'meta', 'sqlar', 'block_roster', 'block_faces', 'model_roster'}


@contextmanager
def open_pack(path, *, write=False):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f'{path}: 未找到游戏包，请先运行 minecraft roster --output 新包.sqlite')
    uri = path.as_uri() + ('?mode=rw' if write else '?mode=ro')
    with closing(sqlite3.connect(uri, uri=True)) as conn, conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'")}
        meta = dict(conn.execute("SELECT key,value FROM meta WHERE key IN ('kind','format_version')")) \
            if 'meta' in tables else {}
        if meta != {'kind': 'pack', 'format_version': '2'}:
            raise ValueError(f"{path}: 需要 v2 游戏包，收到 {meta}。保留原库，用 minecraft roster "
                             "--output 新包.sqlite 另建游戏包，再重新发布")
        if tables != _TABLES:
            raise ValueError(f'{path}: 名单不完整或含制作表，请对干净的 v2 包运行 minecraft roster --output')
        yield conn


def model_roster(path):
    with open_pack(path) as conn:
        result = {}
        for key, mode in conn.execute('SELECT DISTINCT block_id, mode FROM model_roster ORDER BY block_id'):
            if mode not in ('block', 'cube', 'procedural') or key in result:
                raise ValueError(f'{path}: 模型名单过期或有冲突，请重新运行 minecraft roster')
            if mode != 'procedural':
                result[key] = mode
        return result


def read_model(path, key):
    models.validate_key(key)
    name = f'models/blocks/{key}.glb'
    with open_pack(path) as conn:
        row = conn.execute('SELECT mode,sz,typeof(data),length(data) FROM sqlar WHERE name=?', (name,)).fetchone()
        if row is None:
            return None
        mode, size, kind, length = row
        if (type(mode) is not int or mode & 0o170000 != 0o100000 or kind != 'blob'
                or size != length or not 0 < length <= models.MAX_BYTES):
            raise ValueError(f'{path}: {name} 不是有效的未压缩 GLB 原件，请运行 minecraft pack check')
        return conn.execute('SELECT data FROM sqlar WHERE name=?', (name,)).fetchone()[0]


def roster(game, library, *, prefer_game=False):
    with open_pack(game) as conn:
        entries = db.read_roster_rows(conn)
    if not entries:
        raise ValueError(f'{game}: 尚无方块名单，请运行 minecraft roster')
    drafts = {}
    if not prefer_game and Path(library).is_file():
        with closing(db.open_readonly(library)) as conn:
            conn.execute('BEGIN')
            drafts = {b['id']: b for b in db.read_roster_rows(conn)}
    for b in entries:
        if draft := drafts.get(b['id']):
            for field in ('mode', 'all', 'faces'):
                b[field] = draft[field]
    return entries, drafts


def material_key(name):
    if (not re.fullmatch(r'[a-z0-9_-]{1,63}', name)
            or re.fullmatch(r'con|prn|aux|nul|(?:com|lpt)[1-9]', name)):
        raise ValueError(f'材质名 {name!r} 不能用作游戏文件名，请改用 1–63 个小写英文字母、数字、下划线或短横线，避开设备名')
    return name


def referenced(block):
    values = [block['all']] if block['mode'] == 'all' else block['faces'].values()
    return set(values) - {''}


def _bind(conn, block):
    key, mode = block['id'], block['mode']
    if mode not in ('all', 'faces'):
        raise ValueError(f'{key}: 未登记的方块或配对方式，请刷新名单')
    for name in referenced(block):
        material_key(name)
    changed = conn.execute('UPDATE block_roster SET mode=?,all_material=? WHERE block_id=?',
                           (mode, block['all'] if mode == 'all' else '', key))
    if changed.rowcount != 1:
        raise ValueError(f'{key}: 未登记的方块，请刷新名单')
    conn.execute('DELETE FROM block_faces WHERE block_id=?', (key,))
    if mode == 'faces':
        # A local face draft is a complete six-face choice, including explicit clears.
        conn.executemany('INSERT INTO block_faces(block_id, face, material) VALUES(?,?,?)',
                         [(key, face, block['faces'].get(face, '')) for face in channels.FACE_SLOTS])


def _check_opacity(conn, records):
    # An updated PNG can also affect an existing binding outside the current draft.
    with_opacity = {name for name, paint in records.items()
                    if paint['enabled_mask'] & db.AUTHORING_BITS['opacity']
                    or paint['channels']['opacity'][0] != 'default'}
    if with_opacity:
        for block in db.read_roster_rows(conn):
            if not block['translucent'] and (invalid := referenced(block) & with_opacity):
                raise ValueError(f"{block['id']}: 不透明方块不能绑定已启用 Opacity 的材质 {sorted(invalid)}")


def check(game, *args):
    if not Path(game).is_absolute() or not Path(game).is_file():
        raise ValueError('请在 MC PBR 插件偏好设置中指定可信的 minecraft 可执行文件绝对路径')
    try:
        result = subprocess.run([str(game), *args], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('游戏校验超时，未提交发布，请检查 minecraft 可执行文件') from exc
    if result.returncode:
        raise ValueError('游戏校验失败：' + (result.stderr.strip() or result.stdout.strip()
                                       or f'minecraft 退出码 {result.returncode}'))


def publish(path, game, files, bindings=(), records=None):
    """Validate the actual pending changes before releasing SQLite's writer lock."""
    if not files and not bindings:
        raise ValueError('没有可发布的模型、材质或配对')
    with open_pack(path, write=True) as conn:
        for block in bindings:
            _bind(conn, block)
        _check_opacity(conn, records or {})
        conn.executemany(
            'INSERT INTO sqlar(name,mode,mtime,sz,data) VALUES(?,?,0,?,?) '
            'ON CONFLICT(name) DO UPDATE SET mode=excluded.mode,mtime=0,sz=excluded.sz,data=excluded.data',
            [(name, 0o100644, len(data), data) for name, data in files.items()],
        )
        # Backup from another connection would miss uncommitted rows. serialize() sees
        # this transaction, including older WAL commits, without replacing a live DB.
        if not hasattr(conn, 'serialize'):
            raise ValueError('当前 Blender 的 SQLite 不支持事务快照，请使用带 sqlite3.serialize 的版本')
        with TemporaryDirectory() as folder:
            candidate = Path(folder) / 'candidate.sqlite'
            candidate.write_bytes(conn.serialize())
            try:
                check(game, 'pack', 'check', '--combine', candidate)
            except ValueError as exc:
                raise ValueError(f'{path}: {str(exc).replace(str(candidate), str(path))}') from exc
