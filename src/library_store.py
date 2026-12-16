from pathlib import Path
import os


class Library:
    def __init__(self, db):
        self.db = db
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS library_folders(id INTEGER PRIMARY KEY, parent INTEGER NOT NULL, name TEXT NOT NULL COLLATE NOCASE, UNIQUE(parent,name))")
            fields = {row[1] for row in db.execute("PRAGMA table_info(papers)")}
            if "folder" not in fields:
                db.execute("ALTER TABLE papers ADD COLUMN folder INTEGER NOT NULL DEFAULT 0")
            if "hidden" not in fields:
                db.execute("ALTER TABLE papers ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
            if "position" not in fields:
                db.execute("ALTER TABLE papers ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            if "position" not in {row[1] for row in db.execute("PRAGMA table_info(library_folders)")}:
                db.execute("ALTER TABLE library_folders ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            new_membership = not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='library_membership'").fetchone()
            db.execute("CREATE TABLE IF NOT EXISTS library_membership("
                       "path TEXT NOT NULL, folder INTEGER NOT NULL, position INTEGER NOT NULL DEFAULT 0,"
                       "PRIMARY KEY(path,folder))")
            if new_membership:
                db.execute("INSERT INTO library_membership SELECT path,folder,position FROM papers WHERE hidden=0")
            db.execute("CREATE INDEX IF NOT EXISTS library_membership_folder ON library_membership(folder)")

    def folders(self):
        return self.db.execute("SELECT id,parent,name FROM library_folders ORDER BY name COLLATE NOCASE").fetchall()

    def papers(self):
        return self.db.execute("SELECT path,folder FROM library_membership ORDER BY path COLLATE NOCASE,folder").fetchall()

    def entries(self, order):
        items = {}
        for key, parent, name, position in self.db.execute("SELECT id,parent,name,position FROM library_folders"):
            items.setdefault(parent, []).append(("folder", key, name, position, key))
        for added, path, folder, position in self.db.execute(
                "SELECT p.rowid,m.path,m.folder,m.position FROM library_membership m JOIN papers p ON p.path=m.path"):
            items.setdefault(folder, []).append(("paper", path, Path(path).stem.replace("_", " "), position, added))
        for siblings in items.values():
            if order == "manual":
                siblings.sort(key=lambda row: (row[3] == 0, row[3], row[0] != "folder", row[2].casefold(), row[4]))
            elif order == "recent":
                siblings.sort(key=lambda row: (row[0] != "folder", -row[4]))
            else:
                siblings.sort(key=lambda row: (row[2].casefold(), row[4]), reverse=order == "name-desc")
                siblings.sort(key=lambda row: row[0] != "folder")
        return items

    def set_order(self, siblings, folder):
        with self.db:
            for position, (kind, value) in enumerate(siblings, 1):
                if kind == "folder":
                    self.db.execute("UPDATE library_folders SET position=? WHERE id=?", (position, value))
                else:
                    self.db.execute("UPDATE library_membership SET position=? WHERE path=? AND folder=?", (position,value,folder))
                    self.sync_paper(value)

    def add(self, paths, folder):
        with self.db:
            existing = {os.path.normcase(os.path.normpath(path)): path
                        for path, in self.db.execute("SELECT path FROM papers")}
            for path in paths:
                path = str(Path(path).resolve())
                key = os.path.normcase(path)
                previous = existing.get(key)
                if not previous:
                    self.db.execute("INSERT INTO papers(path,folder) VALUES(?,?)", (path, folder))
                    existing[key] = path
                self.db.execute("INSERT OR IGNORE INTO library_membership(path,folder) VALUES(?,?)", (previous or path,folder))
                self.sync_paper(previous or path)

    def sync_paper(self, path):
        """Maintain a representative location for older readers that open this database."""
        row = self.db.execute(
            "SELECT folder,position FROM library_membership WHERE path=? ORDER BY folder LIMIT 1",(path,)).fetchone()
        if row:
            self.db.execute("UPDATE papers SET folder=?,position=?,hidden=0 WHERE path=?", (*row,path))
        else:
            self.db.execute("UPDATE papers SET hidden=1 WHERE path=?", (path,))

    def link(self, path, folder):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO library_membership(path,folder) VALUES(?,?)",(path,folder))
            self.sync_paper(path)

    def create_folder(self, parent, name):
        with self.db:
            return self.db.execute("INSERT INTO library_folders(parent,name) VALUES(?,?)", (parent, name)).lastrowid

    def rename(self, folder, name):
        with self.db:
            self.db.execute("UPDATE library_folders SET name=? WHERE id=?", (name, folder))

    def move(self, kind, value, destination, source=None):
        with self.db:
            if kind == "paper":
                if source != destination:
                    self.db.execute("INSERT OR IGNORE INTO library_membership(path,folder) VALUES(?,?)",(value,destination))
                    if source is not None:
                        self.db.execute("DELETE FROM library_membership WHERE path=? AND folder=?",(value,source))
                    self.sync_paper(value)
                return
            parents = {key: parent for key, parent, _ in self.folders()}
            node = destination
            while node:
                if node == value:
                    raise ValueError("不能把文件夹移入自身或子文件夹。")
                node = parents[node]
            self.db.execute("UPDATE library_folders SET position=CASE WHEN parent=? THEN position ELSE 0 END,parent=? WHERE id=?",
                            (destination, destination, value))

    def remove(self, kind, value, folder=None, include_contents=False):
        with self.db:
            if kind == "paper":
                self.db.execute("DELETE FROM library_membership WHERE path=? AND folder=?", (value,folder))
                self.sync_paper(value)
                return
            parent, = self.db.execute("SELECT parent FROM library_folders WHERE id=?", (value,)).fetchone()
            if include_contents:
                children = [key for key, in self.db.execute(
                    "WITH RECURSIVE branch(id) AS (SELECT ? UNION ALL SELECT f.id FROM library_folders f "
                    "JOIN branch b ON f.parent=b.id) SELECT id FROM branch",(value,))]
                affected = set()
                for child in children:
                    affected.update(path for path, in self.db.execute(
                        "SELECT path FROM library_membership WHERE folder=?",(child,)))
                    self.db.execute("DELETE FROM library_membership WHERE folder=?",(child,))
                    self.db.execute("DELETE FROM library_folders WHERE id=?",(child,))
                for path in affected:
                    self.sync_paper(path)
                return
            self.db.execute("UPDATE library_folders SET parent=?,position=0 WHERE parent=?", (parent, value))
            affected = self.db.execute("SELECT path FROM library_membership WHERE folder=?",(value,)).fetchall()
            self.db.execute("INSERT OR IGNORE INTO library_membership(path,folder) "
                            "SELECT path,? FROM library_membership WHERE folder=?",(parent,value))
            self.db.execute("DELETE FROM library_membership WHERE folder=?",(value,))
            self.db.execute("DELETE FROM library_folders WHERE id=?", (value,))
            for path, in affected:
                self.sync_paper(path)

    def consolidate(self, keep, alternatives):
        with self.db:
            for path in alternatives:
                if path == keep:
                    continue
                self.db.execute("INSERT OR IGNORE INTO library_membership(path,folder,position) "
                                "SELECT ?,folder,position FROM library_membership WHERE path=?",(keep,path))
                self.db.execute("DELETE FROM library_membership WHERE path=?",(path,))
                self.sync_paper(path)
            self.sync_paper(keep)
