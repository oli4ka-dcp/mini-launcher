"""Каталог Modrinth и CurseForge: поиск, карточки, версии, зависимости."""
from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import requests

from . import __version__
from .util import clean_html, load_json, markdown_to_html, now_ts, safe_filename, save_json

USER_AGENT = f"MiniLauncher/{__version__} (+local Minecraft launcher; Windows)"
MODRINTH_API = "https://api.modrinth.com/v2"
CURSEFORGE_API = "https://api.curseforge.com/v1"
CURSEFORGE_GAME_ID = 432
CF_CLASS_IDS = {"mod": 6, "resourcepack": 12, "shader": 6552}
CF_LOADER_IDS = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}
CF_LOADER_NAMES = {1: "forge", 2: "cauldron", 3: "liteloader", 4: "fabric", 5: "quilt", 6: "neoforge"}
CF_LICENSE = {
    2: "MIT",
    3: "GNU GPLv3",
    4: "GNU GPLv2",
    5: "GNU LGPLv3",
    6: "GNU AGPLv3",
    7: "GNU LGPLv2.1",
    9: "BSD",
}
PROJECT_TYPES = ("mod", "resourcepack", "shader", "modpack")
VERSION_TYPE_ORDER = {"release": 0, "beta": 1, "alpha": 2}
KINDS = {"mod": "mods", "resourcepack": "resourcepacks", "shader": "shaderpacks", "modpack": "mods"}
IRIS_PROJECT_ID = "YL57xq9U"
IRIS_PROJECT_SLUG = "iris"

MODRINTH_CATEGORY_LABELS = {
    "adventure": "Приключения",
    "cursed": "Проклятые",
    "decoration": "Декорации",
    "economy": "Экономика",
    "equipment": "Снаряжение",
    "food": "Еда",
    "game-mechanics": "Механики",
    "library": "Библиотеки",
    "magic": "Магия",
    "management": "Управление",
    "minigame": "Мини-игры",
    "mobs": "Мобы",
    "optimization": "Оптимизация",
    "social": "Социальные",
    "storage": "Хранилища",
    "technology": "Технологии",
    "transportation": "Транспорт",
    "utility": "Утилиты",
    "worldgen": "Генерация мира",
    "combat": "Бой",
    "modded": "Для модов",
    "realistic": "Реалистичные",
    "simplistic": "Минимализм",
    "themed": "Тематические",
    "tweaks": "Твики",
    "vanilla-like": "В стиле ванилы",
    "cartoon": "Мультяшные",
    "fantasy": "Фэнтези",
    "semi-realistic": "Полуреалистичные",
}
CF_CATEGORY_LABELS = {
    "world gen": "Генерация мира",
    "technology": "Технологии",
    "magic": "Магия",
    "storage": "Хранилища",
    "adventure and rpg": "Приключения и RPG",
    "map and information": "Карты и информация",
    "cosmetic": "Косметика",
    "addons": "Дополнения",
    "armor, tools, and weapons": "Броня, инструменты и оружие",
    "server utility": "Серверные утилиты",
    "food": "Еда",
    "redstone": "Редстоун",
    "twitch integration": "Интеграция Twitch",
    "mcreator": "MCreator",
    "utility & qol": "Утилиты и удобство",
    "education": "Образование",
    "performance": "Производительность",
    "bug fixes": "Исправления",
    "creativemode": "CreativeMode",
    "horror": "Хоррор",
    "api and library": "API и библиотеки",
    "miscellaneous": "Разное",
    "16x": "16x",
    "32x": "32x",
    "64x": "64x",
    "128x": "128x",
    "256x": "256x",
    "512x and higher": "512x и выше",
    "steampunk": "Стимпанк",
    "photo realistic": "Фотореализм",
    "modern": "Современные",
    "medieval": "Средневековые",
    "traditional": "Традиционные",
    "animated": "Анимированные",
    "mod support": "Поддержка модов",
    "data packs": "Датапаки",
    "font packs": "Шрифты",
    "modjam 2025": "ModJam 2025",
    "realistic": "Реалистичные",
    "fantasy": "Фэнтези",
    "vanilla": "В стиле ванилы",
}


class CatalogError(Exception):
    pass


def _sha1_key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _mr_loader_list(loader: str) -> list[str]:
    loader = (loader or "vanilla").lower()
    if loader in ("fabric",):
        return ["fabric"]
    if loader == "quilt":
        return ["quilt", "fabric"]
    if loader in ("forge", "neoforge"):
        return [loader]
    return []


def _sort_versions(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(v: dict[str, Any]):
        return (
            VERSION_TYPE_ORDER.get(v.get("version_type") or "release", 3),
            -_date_ordinal(v.get("date_published")),
        )

    return sorted(versions, key=key)


def _date_ordinal(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "")
    try:
        from datetime import datetime, timezone

        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _iso(value: Any) -> str:
    if isinstance(value, (int, float)):
        try:
            from datetime import datetime, timezone

            return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            return ""
    return str(value or "")


class Catalog:
    def __init__(self, store):
        self.store = store
        self.http_dir = store.cache_dir / "http"
        self.http_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._mem: dict[str, tuple[float, Any]] = {}

    # ------------------------------------------------------------------ HTTP + cache
    def _cache_path(self, key: str):
        return self.http_dir / f"{key}.json"

    def _cache_get(self, key: str, ttl: float) -> Any | None:
        now = now_ts()
        mem = self._mem.get(key)
        if mem and now - mem[0] <= ttl:
            return mem[1]
        raw = load_json(self._cache_path(key), None)
        if isinstance(raw, dict) and now - float(raw.get("ts") or 0) <= ttl and "data" in raw:
            self._mem[key] = (float(raw["ts"]), raw["data"])
            return raw["data"]
        return None

    def _cache_set(self, key: str, data: Any) -> None:
        self._mem[key] = (now_ts(), data)
        try:
            save_json(self._cache_path(key), {"ts": now_ts(), "data": data})
        except Exception:
            pass

    def _get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        ttl: float = 900,
        timeout: tuple[float, float] = (8, 30),
        retries: int = 2,
        cache_tag: str = "",
    ) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        key_src = url + "?" + json.dumps(params, sort_keys=True, ensure_ascii=False) + "|" + cache_tag
        key = _sha1_key(key_src)
        cached = self._cache_get(key, ttl)
        if cached is not None:
            return cached
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self.session.get(url, params=params, headers=headers, timeout=timeout)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                if resp.status_code >= 400:
                    detail = ""
                    try:
                        body = resp.json()
                        detail = str(body.get("errorMessage") or body.get("error") or body.get("description") or "")[:200]
                    except Exception:
                        detail = resp.text[:160].replace("\n", " ")
                    raise CatalogError(f"HTTP {resp.status_code} от {requests.utils.urlparse(url).netloc}. {detail}".strip())
                data = resp.json()
                self._cache_set(key, data)
                return data
            except CatalogError:
                raise
            except Exception as exc:  # сеть, таймаут, невалидный JSON
                last_error = exc
                if attempt < retries:
                    time.sleep(0.6 * (attempt + 1))
        raise CatalogError(f"Нет связи с сервером ({requests.utils.urlparse(url).netloc}): {last_error}")

    def _post_json(
        self,
        url: str,
        payload: Any,
        params: dict[str, Any] | None = None,
        ttl: float = 0,
        timeout: tuple[float, float] = (8, 60),
        retries: int = 2,
        cache_tag: str = "",
    ) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        body_key = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        key_src = url + "?" + json.dumps(params, sort_keys=True, ensure_ascii=False) + "|" + body_key + "|" + cache_tag
        key = _sha1_key(key_src)
        if ttl > 0:
            cached = self._cache_get(key, ttl)
            if cached is not None:
                return cached
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self.session.post(url, params=params, json=payload, timeout=timeout)
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                if resp.status_code >= 400:
                    detail = ""
                    try:
                        body = resp.json()
                        detail = str(body.get("errorMessage") or body.get("error") or body.get("description") or "")[:200]
                    except Exception:
                        detail = resp.text[:160].replace("\n", " ")
                    raise CatalogError(f"HTTP {resp.status_code} от {requests.utils.urlparse(url).netloc}. {detail}".strip())
                data = resp.json()
                if ttl > 0:
                    self._cache_set(key, data)
                return data
            except CatalogError:
                raise
            except Exception as exc:  # сеть, таймаут, невалидный JSON
                last_error = exc
                if attempt < retries:
                    time.sleep(0.6 * (attempt + 1))
        raise CatalogError(f"Нет связи с сервером ({requests.utils.urlparse(url).netloc}): {last_error}")

    # ------------------------------------------------------------------ MODRINTH
    def _mr_get(self, path: str, params: dict[str, Any] | None = None, ttl: float = 900) -> Any:
        return self._get_json(MODRINTH_API + path, params=params, ttl=ttl, cache_tag="mr")

    def mr_versions_by_hashes(self, hashes: list[str], chunk_size: int = 100) -> dict[str, dict[str, Any]]:
        """Распознаёт версии Modrinth по SHA1 файлов. Ответ: {sha1: версия}."""
        unique = list(dict.fromkeys(str(h or "").lower() for h in hashes if h))
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(unique), max(1, chunk_size)):
            chunk = unique[i:i + max(1, chunk_size)]
            data = self._post_json(
                MODRINTH_API + "/version_files",
                {"hashes": chunk, "algorithm": "sha1"},
                ttl=0,
                cache_tag="mr-hash",
            )
            if not isinstance(data, dict):
                continue
            for sha1, raw in data.items():
                if not isinstance(raw, dict):
                    continue
                version = self._normalize_mr_version(raw, "mod")
                out[str(sha1).lower()] = version
        return out

    def mr_versions_by_ids(self, version_ids: list[str], chunk_size: int = 100) -> dict[str, dict[str, Any]]:
        """Пакетно получает сведения об установленных версиях Modrinth."""
        unique = list(dict.fromkeys(str(v or "") for v in version_ids if v))
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(unique), max(1, chunk_size)):
            chunk = unique[i:i + max(1, chunk_size)]
            raw = self._mr_get("/versions", {"ids": json.dumps(chunk)}, ttl=3600)
            if not isinstance(raw, list):
                continue
            for item in raw:
                if not isinstance(item, dict):
                    continue
                version = self._normalize_mr_version(item, "mod")
                vid = str(item.get("id") or version.get("version_id") or "")
                if vid:
                    version["version_id"] = vid
                    out[vid] = version
        return out

    def mr_latest_by_hashes(self, hashes: list[str], mc_version: str, loader: str = "fabric", chunk_size: int = 100) -> dict[str, dict[str, Any]]:
        """Возвращает последние совместимые версии Modrinth для SHA1 установленных файлов."""
        unique = list(dict.fromkeys(str(h or "").lower() for h in hashes if h))
        loaders = _mr_loader_list(loader)
        out: dict[str, dict[str, Any]] = {}
        if not unique or not loaders:
            return out
        for i in range(0, len(unique), max(1, chunk_size)):
            chunk = unique[i:i + max(1, chunk_size)]
            payload: dict[str, Any] = {"hashes": chunk, "algorithm": "sha1", "loaders": loaders}
            if mc_version:
                payload["game_versions"] = [mc_version]
            data = self._post_json(MODRINTH_API + "/version_files/update", payload, ttl=0, cache_tag="mr-update")
            if not isinstance(data, dict):
                continue
            for sha1, raw in data.items():
                if not isinstance(raw, dict):
                    continue
                version = self._normalize_mr_version(raw, "mod")
                out[str(sha1).lower()] = version
        return out

    def search_modrinth(self, query: str, ptype: str, mc_version: str, loader: str, sort: str, offset: int, limit: int = 20, category: str = "") -> dict[str, Any]:
        ptype = ptype if ptype in PROJECT_TYPES else "mod"
        facets: list[list[str]] = [[f"project_type:{ptype}"]]
        if mc_version:
            facets.append([f"versions:{mc_version}"])
        if ptype == "mod":
            loaders = _mr_loader_list(loader)
            if not loaders:
                return {"items": [], "total": 0, "offset": offset, "limit": limit, "source": "modrinth", "note": "Для модов выберите инстанс с Fabric, Forge, NeoForge или Quilt."}
            facets.append([f"categories:{x}" for x in loaders])
        category = str(category or "").strip()
        if category:
            facets.append([f"categories:{category}"])
        index_map = {"popular": "downloads", "downloads": "downloads", "updated": "updated", "newest": "newest", "relevance": "relevance", "follows": "follows"}
        index = index_map.get(sort, "downloads" if not (query or "").strip() else "relevance")
        data = self._mr_get(
            "/search",
            {
                "query": (query or "").strip(),
                "facets": json.dumps(facets, ensure_ascii=False),
                "index": index,
                "offset": max(0, int(offset)),
                "limit": max(1, min(50, int(limit))),
            },
            ttl=600,
        )
        items = [self._normalize_mr_hit(h, ptype) for h in data.get("hits", [])]
        return {
            "items": items,
            "total": int(data.get("total_hits") or 0),
            "offset": int(offset),
            "limit": int(limit),
            "source": "modrinth",
        }

    def _normalize_mr_hit(self, hit: dict[str, Any], ptype: str) -> dict[str, Any]:
        pid = hit.get("project_id") or hit.get("id")
        slug = hit.get("slug") or pid
        ptype_out = hit.get("project_type") or ptype
        if ptype_out not in PROJECT_TYPES:
            ptype_out = ptype
        categories = hit.get("display_categories") or hit.get("categories") or []
        return {
            "uid": f"modrinth:{pid}",
            "source": "modrinth",
            "id": pid,
            "slug": slug,
            "title": hit.get("title") or slug,
            "summary": hit.get("description") or "",
            "icon_url": hit.get("icon_url") or "",
            "author": hit.get("author") or "",
            "authors": [hit.get("author")] if hit.get("author") else [],
            "downloads": int(hit.get("downloads") or 0),
            "follows": int(hit.get("follows") or 0),
            "categories": list(categories)[:6],
            "project_type": ptype_out,
            "versions": list(hit.get("versions") or []),
            "date_modified": _iso(hit.get("date_modified")),
            "date_created": _iso(hit.get("date_created")),
            "license": hit.get("license") or "",
            "url": f"https://modrinth.com/{ptype_out}/{slug}",
        }

    def mr_versions(self, project_id: str, mc_version: str, loader: str, project_type: str = "mod", ttl: float = 1200) -> list[dict[str, Any]]:
        ptype = project_type if project_type in PROJECT_TYPES else "mod"
        params: dict[str, Any] = {}
        if mc_version:
            params["game_versions"] = json.dumps([mc_version])
        if ptype == "mod":
            loaders = _mr_loader_list(loader)
            if not loaders:
                return []
            params["loaders"] = json.dumps(loaders)
        raw = self._mr_get(f"/project/{project_id}/version", params=params, ttl=ttl)
        if not isinstance(raw, list):
            return []
        versions = [self._normalize_mr_version(v, ptype) for v in raw]
        versions = [v for v in versions if v.get("url") and v.get("filename")]
        return _sort_versions(versions)

    def _normalize_mr_version(self, v: dict[str, Any], ptype: str) -> dict[str, Any]:
        files = v.get("files") or []
        chosen = None
        for f in files:
            if f.get("primary"):
                chosen = f
                break
        if chosen is None and files:
            chosen = files[0]
        chosen = chosen or {}
        deps: list[dict[str, Any]] = []
        for d in v.get("dependencies") or []:
            if not d.get("project_id"):
                continue
            deps.append(
                {
                    "source": "modrinth",
                    "project_id": d.get("project_id"),
                    "version_id": d.get("version_id"),
                    "type": d.get("dependency_type") or "required",
                    "title": None,
                    "slug": None,
                }
            )
        return {
            "source": "modrinth",
            "project_id": v.get("project_id") or "",
            "version_id": v.get("id") or "",
            "name": v.get("name") or v.get("version_number") or "",
            "version_number": v.get("version_number") or v.get("name") or "",
            "version_type": v.get("version_type") or "release",
            "date_published": _iso(v.get("date_published")),
            "downloads": int(v.get("downloads") or 0),
            "game_versions": list(v.get("game_versions") or []),
            "loaders": list(v.get("loaders") or []),
            "filename": chosen.get("filename") or "",
            "url": chosen.get("url") or "",
            "size": int(chosen.get("size") or 0),
            "hashes": chosen.get("hashes") or {},
            "dependencies": deps,
            "kind": KINDS.get(ptype, "mods"),
            "project_type": ptype,
        }

    def mr_version_by_id(self, version_id: str, project_type: str = "mod") -> dict[str, Any]:
        raw = self._mr_get(f"/version/{version_id}", ttl=3600)
        normalized = self._normalize_mr_version(raw, project_type)
        normalized["project_id"] = raw.get("project_id") or normalized.get("project_id") or ""
        return normalized

    def _mr_project_light(self, project_id: str) -> dict[str, Any]:
        try:
            p = self._mr_get(f"/project/{project_id}", ttl=3600)
            return {
                "project_id": p.get("id") or project_id,
                "title": p.get("title") or project_id,
                "slug": p.get("slug") or project_id,
                "icon_url": p.get("icon_url") or "",
                "project_type": p.get("project_type") or "mod",
                "source": "modrinth",
            }
        except Exception:
            return {"project_id": project_id, "title": project_id, "slug": project_id, "icon_url": "", "project_type": "mod", "source": "modrinth"}

    def mr_project_categories(self, project_ids: list[str]) -> dict[str, list[str]]:
        ids = [str(x) for x in project_ids if x]
        out: dict[str, list[str]] = {}
        skip = {"fabric", "forge", "quilt", "neoforge", "minecraft", "mod", "resourcepack", "shader"}
        for i in range(0, len(ids), 100):
            chunk = ids[i:i + 100]
            try:
                rows = self._mr_get("/projects", {"ids": json.dumps(chunk)}, ttl=86400)
            except Exception:
                continue
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and row.get("id"):
                    cats = [str(c) for c in (row.get("categories") or []) if str(c).lower() not in skip]
                    out[str(row["id"])] = cats[:10]
        return out

    def _enrich_dependencies(self, versions: list[dict[str, Any]], source: str) -> None:
        ids: set[str] = set()
        for v in versions:
            for d in v.get("dependencies") or []:
                if d.get("project_id"):
                    ids.add(str(d["project_id"]))
        if not ids:
            return
        found: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=min(4, len(ids))) as pool:
            futures = {}
            for pid in ids:
                futures[pool.submit(self._mr_project_light if source == "modrinth" else self._cf_mod_info, pid)] = pid
            for fut in as_completed(futures):
                pid = futures[fut]
                try:
                    found[pid] = fut.result()
                except Exception:
                    found[pid] = {"project_id": pid, "title": pid, "slug": "", "source": source}
        for v in versions:
            for d in v.get("dependencies") or []:
                info = found.get(str(d.get("project_id") or ""))
                if info:
                    d["title"] = info.get("title") or info.get("name") or d.get("title")
                    d["slug"] = info.get("slug")
                    d["icon_url"] = info.get("icon_url") or ""

    def mr_detail(self, project_id: str, instance: dict[str, Any]) -> dict[str, Any]:
        p = self._mr_get(f"/project/{project_id}", ttl=1200)
        ptype = p.get("project_type") or "mod"
        if ptype not in PROJECT_TYPES:
            raise CatalogError("Этот тип проекта пока не поддерживается (поддерживаются моды, ресурспаки и шейдеры).")
        mc_version = instance.get("mc_version") or ""
        loader = instance.get("loader") or "vanilla"
        versions = self.mr_versions(project_id, mc_version, loader, ptype)
        total_versions = len(versions)
        versions = versions[:30]
        self._enrich_dependencies(versions, "modrinth")
        license_obj = p.get("license") or {}
        license_name = license_obj.get("name") or license_obj.get("id") or ""
        gallery = []
        for g in p.get("gallery") or []:
            full_url = g.get("raw_url") or g.get("url")
            if not full_url:
                continue
            gallery.append(
                {
                    "url": full_url,
                    "thumbnail": g.get("thumbnail_url") or full_url,
                    "title": g.get("title") or "",
                    "description": g.get("description") or "",
                    "featured": bool(g.get("featured")),
                }
            )
        gallery.sort(key=lambda x: (not x.get("featured"),))
        links = {
            "site": f"https://modrinth.com/{ptype}/{p.get('slug') or project_id}",
            "source": p.get("source_url") or "",
            "issues": p.get("issues_url") or "",
            "wiki": p.get("wiki_url") or "",
            "discord": p.get("discord_url") or "",
        }
        auto_note, auto_deps = self._shader_auto_note(ptype, loader, project_id, "modrinth")
        return {
            "uid": f"modrinth:{p.get('id') or project_id}",
            "source": "modrinth",
            "id": p.get("id") or project_id,
            "slug": p.get("slug") or project_id,
            "title": p.get("title") or project_id,
            "summary": p.get("description") or "",
            "icon_url": p.get("icon_url") or "",
            "author": "",
            "authors": [],
            "downloads": int(p.get("downloads") or 0),
            "follows": int(p.get("followers") or 0),
            "categories": list(p.get("categories") or p.get("additional_categories") or [])[:10],
            "loaders": list(p.get("loaders") or []),
            "game_versions": list(p.get("game_versions") or []),
            "project_type": ptype,
            "body_html": markdown_to_html(p.get("body") or ""),
            "gallery": gallery,
            "links": links,
            "license": {"name": license_name, "url": license_obj.get("url") or ""},
            "updated": _iso(p.get("updated")),
            "published": _iso(p.get("published")),
            "client_side": p.get("client_side") or "",
            "server_side": p.get("server_side") or "",
            "url": links["site"],
            "versions": versions,
            "total_versions": total_versions,
            "compatible": bool(versions),
            "mc_version": mc_version,
            "loader": loader,
            "auto_note": auto_note,
            "auto_dependencies": auto_deps,
            "source_label": "Modrinth",
        }

    def modpack_detail(self, project_id: str) -> dict[str, Any]:
        p = self._mr_get(f"/project/{project_id}", ttl=1200)
        if not isinstance(p, dict):
            raise CatalogError("Не удалось получить информацию о сборке")
        if (p.get("project_type") or "") != "modpack":
            raise CatalogError("Этот проект не является сборкой Modrinth")
        versions = self.mr_versions(project_id, "", "", "modpack")
        total_versions = len(versions)
        versions = versions[:40]
        license_obj = p.get("license") or {}
        license_name = license_obj.get("name") or license_obj.get("id") or ""
        gallery = []
        for g in p.get("gallery") or []:
            full_url = g.get("raw_url") or g.get("url")
            if not full_url:
                continue
            gallery.append({
                "url": full_url,
                "thumbnail": g.get("thumbnail_url") or full_url,
                "title": g.get("title") or "",
                "description": g.get("description") or "",
                "featured": bool(g.get("featured")),
            })
        gallery.sort(key=lambda x: (not x.get("featured"),))
        slug = p.get("slug") or project_id
        links = {
            "site": f"https://modrinth.com/modpack/{slug}",
            "source": p.get("source_url") or "",
            "issues": p.get("issues_url") or "",
            "wiki": p.get("wiki_url") or "",
            "discord": p.get("discord_url") or "",
        }
        return {
            "uid": f"modrinth:{p.get('id') or project_id}",
            "source": "modrinth",
            "id": p.get("id") or project_id,
            "slug": slug,
            "title": p.get("title") or slug,
            "summary": p.get("description") or "",
            "icon_url": p.get("icon_url") or "",
            "author": "",
            "downloads": int(p.get("downloads") or 0),
            "follows": int(p.get("followers") or 0),
            "categories": list(p.get("categories") or p.get("additional_categories") or [])[:10],
            "loaders": list(p.get("loaders") or []),
            "game_versions": list(p.get("game_versions") or []),
            "project_type": "modpack",
            "body_html": markdown_to_html(p.get("body") or ""),
            "gallery": gallery,
            "links": links,
            "license": {"name": license_name, "url": license_obj.get("url") or ""},
            "updated": _iso(p.get("updated")),
            "published": _iso(p.get("published")),
            "url": links["site"],
            "versions": versions,
            "total_versions": total_versions,
            "source_label": "Modrinth",
        }

    def _modpack_pack(self, version: dict[str, Any]) -> Any:
        url = str(version.get("url") or "")
        filename = str(version.get("filename") or "")
        if not url or not filename:
            raise CatalogError("У выбранной версии сборки нет файла .mrpack")
        name = safe_filename(filename)
        if not name.lower().endswith(".mrpack"):
            name += ".mrpack"
        folder = self.store.cache_dir / "modpacks"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        expected_sha1 = str((version.get("hashes") or {}).get("sha1") or "").lower()
        if target.is_file() and target.stat().st_size > 0:
            digest = hashlib.sha1()
            with open(target, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    digest.update(chunk)
            if not expected_sha1 or digest.hexdigest().lower() == expected_sha1:
                return target
        part = target.with_name(target.name + ".part")
        digest = hashlib.sha1()
        try:
            with self.session.get(url, stream=True, timeout=(10, 120), headers={"User-Agent": USER_AGENT}) as resp:
                resp.raise_for_status()
                with open(part, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=256 * 1024):
                        if not chunk:
                            continue
                        f.write(chunk)
                        digest.update(chunk)
            if expected_sha1 and digest.hexdigest().lower() != expected_sha1:
                raise CatalogError("Файл сборки повреждён при загрузке (не совпала контрольная сумма)")
            part.replace(target)
            return target
        finally:
            try:
                if part.exists():
                    part.unlink()
            except OSError:
                pass

    def modpack_contents(self, project_id: str, version_id: str = "") -> dict[str, Any]:
        if version_id:
            version = self.mr_version_by_id(version_id, "modpack")
        else:
            versions = self.mr_versions(project_id, "", "", "modpack")
            if not versions:
                raise CatalogError("У сборки нет доступных версий")
            version = versions[0]
        cache_key = _sha1_key(f"modpack-contents|{project_id}|{version_id}|{version.get('version_id') or ''}")
        cached = self._cache_get(cache_key, 3600)
        if isinstance(cached, dict):
            return cached
        pack_path = self._modpack_pack(version)
        try:
            with zipfile.ZipFile(pack_path) as zf:
                try:
                    manifest = json.loads(zf.read("modrinth.index.json").decode("utf-8"))
                except KeyError as exc:
                    raise CatalogError("В архиве сборки нет modrinth.index.json") from exc
                except Exception as exc:
                    raise CatalogError("Не удалось прочитать описание сборки") from exc
        except zipfile.BadZipFile as exc:
            raise CatalogError("Файл сборки повреждён (не ZIP/.mrpack)") from exc
        if not isinstance(manifest, dict):
            raise CatalogError("Некорректное описание сборки")
        files = []
        for entry in manifest.get("files") or []:
            if not isinstance(entry, dict):
                continue
            env = entry.get("env") or {}
            if str(env.get("client") or "required").lower() == "unsupported":
                continue
            path = str(entry.get("path") or "").replace("\\", "/").strip()
            if not path:
                continue
            files.append(entry)
        hashes = []
        for entry in files:
            sha = str((entry.get("hashes") or {}).get("sha1") or "").lower()
            if sha:
                hashes.append(sha)
        versions_by_hash: dict[str, dict[str, Any]] = {}
        if hashes:
            try:
                versions_by_hash = self.mr_versions_by_hashes(hashes)
            except Exception:
                versions_by_hash = {}
        project_ids = sorted({str(v.get("project_id") or "") for v in versions_by_hash.values() if v.get("project_id")})
        projects: dict[str, dict[str, Any]] = {}
        for i in range(0, len(project_ids), 100):
            chunk = project_ids[i:i + 100]
            try:
                rows = self._mr_get("/projects", {"ids": json.dumps(chunk)}, ttl=86400)
            except Exception:
                continue
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and row.get("id"):
                    projects[str(row["id"])] = row
        mods: list[dict[str, Any]] = []
        resourcepacks: list[dict[str, Any]] = []
        shaderpacks: list[dict[str, Any]] = []
        other_count = 0

        def item_for(entry: dict[str, Any]) -> dict[str, Any]:
            path = str(entry.get("path") or "").replace("\\", "/").strip()
            sha = str((entry.get("hashes") or {}).get("sha1") or "").lower()
            ver = versions_by_hash.get(sha) or {}
            pid = str(ver.get("project_id") or "")
            proj = projects.get(pid) or {}
            filename = path.split("/")[-1]
            return {
                "path": path,
                "filename": filename,
                "size": int(entry.get("fileSize") or 0),
                "title": str(proj.get("title") or ver.get("name") or filename),
                "icon_url": str(proj.get("icon_url") or ""),
                "project_id": pid,
                "version_number": str(ver.get("version_number") or ""),
            }

        for entry in files:
            path = str(entry.get("path") or "").replace("\\", "/")
            if path.startswith(("mods/", "coremods/")):
                mods.append(item_for(entry))
            elif path.startswith(("resourcepacks/", "texturepacks/")):
                resourcepacks.append(item_for(entry))
            elif path.startswith("shaderpacks/"):
                shaderpacks.append(item_for(entry))
            else:
                other_count += 1
        for items in (mods, resourcepacks, shaderpacks):
            items.sort(key=lambda x: x["title"].lower())
        result = {
            "version_id": str(version.get("version_id") or ""),
            "version_name": str(version.get("name") or version.get("version_number") or ""),
            "dependencies": manifest.get("dependencies") or {},
            "mods": mods,
            "resourcepacks": resourcepacks,
            "shaderpacks": shaderpacks,
            "other_count": other_count,
            "total_files": len(files),
        }
        self._cache_set(cache_key, result)
        return result

    def _shader_auto_note(self, ptype: str, loader: str, project_id: str, source: str) -> tuple[str, list[dict[str, Any]]]:
        if ptype != "shader":
            return "", []
        if loader in ("fabric", "quilt", "neoforge"):
            if source == "modrinth" and project_id in (IRIS_PROJECT_ID, IRIS_PROJECT_SLUG, "iris"):
                return "Iris уже выбран — при установке также подтянутся его обязательные зависимости.", []
            return "Для шейдера автоматически установим Iris и его зависимости (Sodium и др.) из Modrinth.", [
                {"project_id": IRIS_PROJECT_ID, "slug": IRIS_PROJECT_SLUG, "title": "Iris Shaders", "source": "modrinth", "type": "required", "auto": True}
            ]
        if loader == "forge":
            return "Для шейдеров на Forge нужен Oculus или OptiFine — установите их отдельно.", []
        return "В vanilla-инстансе шейдеры не отобразятся: создайте инстанс Fabric/NeoForge — Iris установится автоматически.", []

    # ------------------------------------------------------------------ CURSEFORGE
    def _cf_base_headers(self) -> tuple[str, dict[str, str], str]:
        key = (self.store.settings.get("cf_api_key") or "").strip()
        if key:
            return CURSEFORGE_API, {"x-api-key": key, "Accept": "application/json"}, f"cf-official-{_sha1_key(key)[:8]}"
        proxy = (self.store.settings.get("cf_proxy_url") or "").strip().rstrip("/")
        if not proxy:
            raise CatalogError("Не указан адрес API CurseForge. Проверьте настройки каталога.")
        return proxy, {"Accept": "application/json"}, f"cf-proxy-{_sha1_key(proxy)[:8]}"

    def _cf_get(self, path: str, params: dict[str, Any] | None = None, ttl: float = 900) -> Any:
        base, headers, tag = self._cf_base_headers()
        try:
            data = self._get_json(base + path, params=params, headers=headers, ttl=ttl, cache_tag=tag)
        except CatalogError as exc:
            key = (self.store.settings.get("cf_api_key") or "").strip()
            proxy = (self.store.settings.get("cf_proxy_url") or "").strip().rstrip("/")
            if key and proxy and "HTTP 40" in str(exc):
                try:
                    data = self._get_json(proxy + path, params=params, headers={"Accept": "application/json"}, ttl=ttl, cache_tag=f"cf-proxy-{_sha1_key(proxy)[:8]}")
                    return data
                except CatalogError:
                    pass
            raise self._cf_friendly_error(exc)
        return data

    def _cf_friendly_error(self, exc: Exception) -> CatalogError:
        text = str(exc)
        if "HTTP 403" in text or "HTTP 401" in text:
            key = (self.store.settings.get("cf_api_key") or "").strip()
            if key:
                return CatalogError("CurseForge отклонил API-ключ (401/403). Проверьте ключ в настройках или очистите его, чтобы использовать публичный прокси.")
            return CatalogError("CurseForge временно отклонил запрос (403). Повторите позже или укажите свой API-ключ в настройках.")
        if "HTTP 429" in text:
            return CatalogError("Слишком много запросов к CurseForge. Подождите немного или укажите свой API-ключ в настройках.")
        return CatalogError(f"Ошибка CurseForge: {text}")

    def search_curseforge(self, query: str, ptype: str, mc_version: str, loader: str, sort: str, offset: int, limit: int = 20, category: str = "") -> dict[str, Any]:
        ptype = ptype if ptype in PROJECT_TYPES else "mod"
        class_id = CF_CLASS_IDS[ptype]
        sort_map = {"popular": 2, "downloads": 6, "updated": 3, "newest": 11, "relevance": 2}
        sort_field = sort_map.get(sort, 2 if not (query or "").strip() else 2)
        params: dict[str, Any] = {
            "gameId": CURSEFORGE_GAME_ID,
            "classId": class_id,
            "index": max(0, int(offset)),
            "pageSize": max(1, min(50, int(limit))),
            "sortField": sort_field,
            "sortOrder": "desc",
        }
        if (query or "").strip():
            params["searchFilter"] = query.strip()
        if mc_version:
            params["gameVersion"] = mc_version
        if ptype == "mod":
            if loader == "vanilla":
                return {"items": [], "total": 0, "offset": offset, "limit": limit, "source": "curseforge", "note": "Для модов выберите инстанс с Fabric, Forge, NeoForge или Quilt."}
            if loader in CF_LOADER_IDS:
                params["modLoaderType"] = CF_LOADER_IDS[loader]
        category_id = str(category or "").strip()
        if category_id.isdigit():
            params["categoryId"] = int(category_id)
        data = self._cf_get("/mods/search", params=params, ttl=600)
        items = [self._normalize_cf_hit(h, ptype) for h in data.get("data") or []]
        pagination = data.get("pagination") or {}
        return {
            "items": items,
            "total": int(pagination.get("totalCount") or len(items)),
            "offset": int(offset),
            "limit": int(limit),
            "source": "curseforge",
        }

    def _normalize_cf_hit(self, h: dict[str, Any], ptype: str) -> dict[str, Any]:
        slug = h.get("slug") or str(h.get("id"))
        logos = h.get("logo") or {}
        logo = logos.get("thumbnailUrl") or logos.get("url") or "" if isinstance(logos, dict) else ""
        cats = [c.get("name") for c in (h.get("categories") or []) if isinstance(c, dict) and c.get("name")]
        authors = [a.get("name") for a in (h.get("authors") or []) if isinstance(a, dict) and a.get("name")]
        links = h.get("links") or {}
        return {
            "uid": f"curseforge:{h.get('id')}",
            "source": "curseforge",
            "id": str(h.get("id")),
            "slug": slug,
            "title": h.get("name") or slug,
            "summary": h.get("summary") or "",
            "icon_url": logo,
            "author": authors[0] if authors else "",
            "authors": authors,
            "downloads": int(h.get("downloadCount") or 0),
            "follows": int(h.get("thumbsUpCount") or 0),
            "categories": cats[:6],
            "project_type": ptype,
            "date_modified": _iso(h.get("dateModified")),
            "date_created": _iso(h.get("dateCreated")),
            "license": "",
            "url": links.get("websiteUrl") or f"https://www.curseforge.com/minecraft/{self._cf_url_segment(ptype)}/{slug}",
            "allow_mod_distribution": bool(h.get("allowModDistribution", True)),
        }

    @staticmethod
    def _cf_url_segment(ptype: str) -> str:
        return {"mod": "mc-mods", "resourcepack": "texture-packs", "shader": "shaders"}.get(ptype, "mc-mods")

    def _cf_mod_info(self, mod_id: str) -> dict[str, Any]:
        data = self._cf_get(f"/mods/{mod_id}", ttl=3600)
        mod = (data.get("data") if isinstance(data, dict) else data) or {}
        if not isinstance(mod, dict):
            mod = {}
        logos = mod.get("logo") or {}
        authors = [a.get("name") for a in (mod.get("authors") or []) if isinstance(a, dict) and a.get("name")]
        cats = [c.get("name") for c in (mod.get("categories") or []) if isinstance(c, dict) and c.get("name")]
        return {
            "project_id": str(mod.get("id") or mod_id),
            "title": mod.get("name") or str(mod_id),
            "slug": mod.get("slug") or str(mod_id),
            "icon_url": (logos.get("thumbnailUrl") or logos.get("url") or "") if isinstance(logos, dict) else "",
            "project_type": "mod",
            "authors": authors,
            "categories": cats,
            "source": "curseforge",
        }

    def cf_files_for(self, mod_id: str, mc_version: str, loader: str, ptype: str = "mod", ttl: float = 1200) -> list[dict[str, Any]]:
        ptype = ptype if ptype in PROJECT_TYPES else "mod"
        if ptype == "mod" and loader not in CF_LOADER_IDS:
            return []
        params: dict[str, Any] = {"index": 0, "pageSize": 50}
        if mc_version:
            params["gameVersion"] = mc_version
        if ptype == "mod":
            params["modLoaderType"] = CF_LOADER_IDS[loader]
        data = self._cf_get(f"/mods/{mod_id}/files", params=params, ttl=ttl)
        files = (data.get("data") if isinstance(data, dict) else data) or []
        if not isinstance(files, list):
            files = []
        normalized: list[dict[str, Any]] = []
        for f in files:
            item = self._normalize_cf_file(f, mod_id, ptype)
            if not item:
                continue
            if mc_version and mc_version not in (item.get("game_versions") or []):
                continue
            if ptype == "mod":
                gl = {x.lower() for x in item.get("game_versions") or []}
                allowed = {"fabric", "quilt"} if loader == "quilt" else {loader}
                if not (gl & allowed):
                    continue
            normalized.append(item)
        return _sort_versions(normalized)

    def _normalize_cf_file(self, f: dict[str, Any], mod_id: str, ptype: str) -> dict[str, Any] | None:
        url = f.get("downloadUrl")
        filename = f.get("fileName") or ""
        if not url or not filename:
            return None
        deps: list[dict[str, Any]] = []
        for d in f.get("dependencies") or []:
            rel = int(d.get("relationType") or 0)
            if rel not in (2, 3, 6):
                continue
            deps.append(
                {
                    "source": "curseforge",
                    "project_id": str(d.get("modId") or ""),
                    "version_id": None,
                    "type": "required" if rel in (3, 6) else "optional",
                    "title": None,
                    "slug": None,
                }
            )
        rel_type = int(f.get("releaseType") or 1)
        vtype = {1: "release", 2: "beta", 3: "alpha"}.get(rel_type, "release")
        gv = [str(x) for x in (f.get("gameVersions") or [])]
        return {
            "source": "curseforge",
            "project_id": str(mod_id),
            "version_id": str(f.get("id")),
            "name": f.get("displayName") or filename,
            "version_number": filename,
            "version_type": vtype,
            "date_published": _iso(f.get("fileDate")),
            "downloads": int(f.get("downloadCount") or 0),
            "game_versions": gv,
            "loaders": [x.lower() for x in gv if x.lower() in ("fabric", "forge", "neoforge", "quilt")],
            "filename": filename,
            "url": url,
            "size": int(f.get("fileLength") or 0),
            "hashes": {"sha1": self._cf_sha1(f.get("hashes"))},
            "dependencies": deps,
            "kind": KINDS.get(ptype, "mods"),
            "project_type": ptype,
        }

    @staticmethod
    def _cf_sha1(hashes: Any) -> str:
        if isinstance(hashes, list):
            for h in hashes:
                if isinstance(h, dict) and int(h.get("algo") or 0) == 1:
                    return str(h.get("value") or "")
            return ""
        if isinstance(hashes, dict):
            return str(hashes.get("sha1") or hashes.get("value") or "")
        return ""

    def cf_file_by_id(self, mod_id: str, file_id: str, ptype: str = "mod") -> dict[str, Any]:
        data = self._cf_get(f"/mods/{mod_id}/files/{file_id}", ttl=3600)
        f = (data.get("data") if isinstance(data, dict) and "data" in data else data) or {}
        if not isinstance(f, dict):
            raise CatalogError("Файл CurseForge не найден")
        item = self._normalize_cf_file(f, mod_id, ptype)
        if not item:
            raise CatalogError("Этот файл недоступен для скачивания (автор запретил распространение через API).")
        return item

    def cf_detail(self, mod_id: str, instance: dict[str, Any]) -> dict[str, Any]:
        data = self._cf_get(f"/mods/{mod_id}", ttl=1200)
        mod = (data.get("data") if isinstance(data, dict) else data) or {}
        if not isinstance(mod, dict) or not mod.get("id"):
            raise CatalogError("Проект CurseForge не найден")
        ptype = "mod"
        class_id = mod.get("classId")
        for k, cid in CF_CLASS_IDS.items():
            if cid == class_id:
                ptype = k
                break
        mc_version = instance.get("mc_version") or ""
        loader = instance.get("loader") or "vanilla"
        desc_html = ""
        try:
            d = self._cf_get(f"/mods/{mod_id}/description", ttl=3600)
            if isinstance(d, str):
                desc_html = d
            elif isinstance(d, dict) and isinstance(d.get("data"), str):
                desc_html = d.get("data")
            else:
                desc_html = ""
        except CatalogError:
            desc_html = ""
        versions = self.cf_files_for(str(mod.get("id") or mod_id), mc_version, loader, ptype)
        total_versions = len(versions)
        versions = versions[:30]
        self._enrich_dependencies(versions, "curseforge")

        logo = mod.get("logo") or {}
        icon = (logo.get("url") or logo.get("thumbnailUrl") or "") if isinstance(logo, dict) else ""
        authors = [a.get("name") for a in (mod.get("authors") or []) if isinstance(a, dict) and a.get("name")]
        cats = [c.get("name") for c in (mod.get("categories") or []) if isinstance(c, dict) and c.get("name")]
        gallery = []
        for s in mod.get("screenshots") or []:
            if not s.get("url"):
                continue
            gallery.append({"url": s.get("url"), "thumbnail": s.get("thumbnailUrl") or s.get("url"), "title": s.get("title") or "", "description": s.get("description") or "", "featured": False})
        links_raw = mod.get("links") or {}
        slug = mod.get("slug") or str(mod.get("id"))
        site = links_raw.get("websiteUrl") or f"https://www.curseforge.com/minecraft/{self._cf_url_segment(ptype)}/{slug}"
        links = {
            "site": site,
            "source": links_raw.get("sourceUrl") or "",
            "issues": links_raw.get("issuesUrl") or "",
            "wiki": links_raw.get("wikiUrl") or "",
            "discord": "",
        }
        auto_note, auto_deps = self._shader_auto_note(ptype, loader, str(mod.get("id") or mod_id), "curseforge")
        lic_raw = mod.get("licenseType")
        try:
            lic = CF_LICENSE.get(int(lic_raw or 0), "Лицензия проекта")
        except (TypeError, ValueError):
            lic = str(lic_raw or "").strip() or "Лицензия проекта"
        return {
            "uid": f"curseforge:{mod.get('id')}",
            "source": "curseforge",
            "id": str(mod.get("id") or mod_id),
            "slug": slug,
            "title": mod.get("name") or slug,
            "summary": mod.get("summary") or "",
            "icon_url": icon,
            "author": authors[0] if authors else "",
            "authors": authors,
            "downloads": int(mod.get("downloadCount") or 0),
            "follows": int(mod.get("thumbsUpCount") or 0),
            "categories": cats[:10],
            "loaders": list({x.lower() for v in versions for x in (v.get("loaders") or [])}),
            "game_versions": [mc_version] if mc_version else [],
            "project_type": ptype,
            "body_html": clean_html(desc_html),
            "gallery": gallery,
            "links": links,
            "license": {"name": lic, "url": ""},
            "updated": _iso(mod.get("dateModified")),
            "published": _iso(mod.get("dateReleased") or mod.get("dateCreated")),
            "client_side": "",
            "server_side": "",
            "url": site,
            "versions": versions,
            "total_versions": total_versions,
            "compatible": bool(versions),
            "mc_version": mc_version,
            "loader": loader,
            "auto_note": auto_note,
            "auto_dependencies": auto_deps,
            "source_label": "CurseForge",
            "allow_mod_distribution": bool(mod.get("allowModDistribution", True)),
        }

    # ------------------------------------------------------------------ common
    def categories(self, source: str, ptype: str) -> dict[str, Any]:
        source = (source or "modrinth").lower()
        ptype = ptype if ptype in PROJECT_TYPES else "mod"
        if source == "curseforge":
            data = self._cf_get("/categories", {"gameId": CURSEFORGE_GAME_ID}, ttl=86400)
            rows = data.get("data") if isinstance(data, dict) else data
            class_id = CF_CLASS_IDS[ptype]
            items: list[dict[str, str]] = []
            for row in rows or []:
                if not isinstance(row, dict) or row.get("classId") != class_id:
                    continue
                parent = row.get("parentCategoryId")
                if ptype == "mod" and parent not in (None, 0, class_id):
                    continue
                name = str(row.get("name") or "").strip()
                if not name:
                    continue
                items.append({
                    "id": str(row.get("id") or ""),
                    "name": name,
                    "label": CF_CATEGORY_LABELS.get(name.lower(), name),
                })
            items.sort(key=lambda item: item["label"].lower())
            return {"source": "curseforge", "project_type": ptype, "items": items}
        data = self._mr_get("/tag/category", ttl=86400)
        items = []
        for row in data if isinstance(data, list) else []:
            if not isinstance(row, dict):
                continue
            if row.get("project_type") != ptype or row.get("header") != "categories":
                continue
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            items.append({
                "id": name,
                "name": name,
                "label": MODRINTH_CATEGORY_LABELS.get(name.lower(), name.replace("-", " ").capitalize()),
            })
        items.sort(key=lambda item: item["label"].lower())
        return {"source": "modrinth", "project_type": ptype, "items": items}

    def search(self, source: str, query: str, ptype: str, mc_version: str, loader: str, sort: str, offset: int = 0, limit: int = 20, category: str = "") -> dict[str, Any]:
        source = (source or "modrinth").lower()
        if source == "curseforge":
            result = self.search_curseforge(query, ptype, mc_version, loader, sort, offset, limit, category)
            result["using_proxy"] = not bool((self.store.settings.get("cf_api_key") or "").strip())
            return result
        return self.search_modrinth(query, ptype, mc_version, loader, sort, offset, limit, category)

    def detail(self, source: str, project_id: str, instance: dict[str, Any]) -> dict[str, Any]:
        source = (source or "modrinth").lower()
        if source == "curseforge":
            detail = self.cf_detail(str(project_id), instance)
            detail["using_proxy"] = not bool((self.store.settings.get("cf_api_key") or "").strip())
            return detail
        return self.mr_detail(project_id, instance)

    def test_curseforge(self) -> dict[str, Any]:
        started = time.time()
        try:
            data = self._cf_get("/mods/search", {"gameId": CURSEFORGE_GAME_ID, "index": 0, "pageSize": 1, "classId": 6, "sortField": 2, "sortOrder": "desc"}, ttl=0)
            count = len(data.get("data") or [])
            return {
                "ok": True,
                "latency_ms": int((time.time() - started) * 1000),
                "using_proxy": not bool((self.store.settings.get("cf_api_key") or "").strip()),
                "message": "CurseForge отвечает" + (" (публичный API-прокси)" if not (self.store.settings.get("cf_api_key") or "").strip() else " (ваш API-ключ)"),
                "sample": count,
            }
        except Exception as exc:
            return {"ok": False, "latency_ms": int((time.time() - started) * 1000), "message": str(exc)}

    # ------------------------------------------------------------------ versions for instance creation
    def minecraft_versions(self) -> dict[str, Any]:
        data = self._get_json("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", ttl=21600, cache_tag="mojang")
        latest = data.get("latest") or {}
        versions = []
        for v in data.get("versions") or []:
            if v.get("type") != "release":
                continue
            versions.append({"id": v.get("id"), "type": v.get("type"), "released": (v.get("releaseTime") or "")[:10]})
        return {"latest": latest, "versions": versions, "snapshots": [v.get("id") for v in (data.get("versions") or []) if v.get("type") == "snapshot"][:20]}

    def loader_versions(self, loader: str, mc_version: str) -> dict[str, Any]:
        loader = (loader or "vanilla").lower()
        if loader == "vanilla":
            return {"loader": loader, "mc_version": mc_version, "versions": [], "note": ""}
        if loader == "fabric":
            try:
                data = self._get_json(f"https://meta.fabricmc.net/v2/versions/loader/{mc_version}", ttl=3600, cache_tag="fabric")
                vs = []
                for item in data or []:
                    lv = (item.get("loader") or {}).get("version")
                    if lv and lv not in vs:
                        vs.append(lv)
                return {"loader": loader, "mc_version": mc_version, "versions": vs[:40], "note": "" if vs else "Fabric не поддерживает эту версию Minecraft"}
            except CatalogError as exc:
                return {"loader": loader, "mc_version": mc_version, "versions": [], "note": str(exc)}
        if loader == "quilt":
            try:
                data = self._get_json(f"https://meta.quiltmc.org/v3/versions/loader/{mc_version}", ttl=3600, cache_tag="quilt")
                vs = []
                for item in data or []:
                    lv = (item.get("loader") or {}).get("version")
                    if lv and lv not in vs:
                        vs.append(lv)
                return {"loader": loader, "mc_version": mc_version, "versions": vs[:40], "note": "" if vs else "Quilt не поддерживает эту версию Minecraft"}
            except CatalogError as exc:
                return {"loader": loader, "mc_version": mc_version, "versions": [], "note": str(exc)}
        if loader == "forge":
            try:
                import xml.etree.ElementTree as ET

                promos = self._get_json("https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json", ttl=3600, cache_tag="forge-promos").get("promos") or {}
                xml_text = self.session.get("https://maven.minecraftforge.net/net/minecraftforge/forge/maven-metadata.xml", timeout=(8, 30)).text
                root = ET.fromstring(xml_text)
                all_versions = [el.text or "" for el in root.findall("./versioning/versions/version")]
                prefix = f"{mc_version}-"
                parsed: list[tuple[str, str]] = []
                for full in all_versions:
                    if full.startswith(prefix):
                        suffix = full[len(prefix):]
                        if suffix and suffix not in [x[0] for x in parsed]:
                            parsed.append((suffix, full))
                rec = promos.get(f"{mc_version}-recommended")
                lat = promos.get(f"{mc_version}-latest")
                parsed.sort(key=lambda x: self._version_sort_key(x[0]), reverse=True)

                def order(item: tuple[str, str]):
                    ver = item[0]
                    return (0 if ver == rec else 1 if ver == lat else 2, -self._version_sort_key(ver)[0], -self._version_sort_key(ver)[1], -self._version_sort_key(ver)[2])

                parsed.sort(key=order)
                return {"loader": loader, "mc_version": mc_version, "versions": [x[0] for x in parsed[:40]], "recommended": rec, "latest": lat, "note": "" if parsed else "Forge не найден для этой версии Minecraft"}
            except Exception as exc:
                return {"loader": loader, "mc_version": mc_version, "versions": [], "note": f"Не удалось получить версии Forge: {exc}"}
        if loader == "neoforge":
            try:
                import xml.etree.ElementTree as ET

                parts = mc_version.split(".")
                if len(parts) < 2 or (parts[1] == "20" and (len(parts) < 3 or parts[2] == "1")):
                    return {"loader": loader, "mc_version": mc_version, "versions": [], "note": "NeoForge для 1.20.1 не поддерживается — используйте Forge"}
                prefix = ".".join(parts[1:]) + "."
                xml_text = self.session.get("https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml", timeout=(8, 30)).text
                root = ET.fromstring(xml_text)
                all_versions = [el.text or "" for el in root.findall("./versioning/versions/version")]
                vs = [v for v in all_versions if v.startswith(prefix) and "beta" not in v.lower()]
                vs.sort(key=self._version_sort_key, reverse=True)
                if not vs:
                    vs = [v for v in all_versions if v.startswith(prefix) and "beta" in v.lower()]
                    vs.sort(key=self._version_sort_key, reverse=True)
                return {"loader": loader, "mc_version": mc_version, "versions": vs[:40], "note": "" if vs else "NeoForge не найден для этой версии Minecraft"}
            except Exception as exc:
                return {"loader": loader, "mc_version": mc_version, "versions": [], "note": f"Не удалось получить версии NeoForge: {exc}"}
        return {"loader": loader, "mc_version": mc_version, "versions": [], "note": "Неизвестный загрузчик"}

    @staticmethod
    def _version_sort_key(ver: str) -> tuple:
        nums = [int(x) for x in re.findall(r"\d+", ver)]
        return tuple(nums + [0] * (5 - len(nums))) if len(nums) < 5 else tuple(nums[:5])
