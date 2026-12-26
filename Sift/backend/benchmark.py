import json
import logging
from datetime import date
from fastapi.responses import JSONResponse
from backend.inspector.fetch import Refused
from backend.search.enrichment import resolve_role


def install_benchmark(app):

    def error(code, message):
        return JSONResponse({
            "error": {"code": code, "message": message}
        })

    def warnings(items):
        output = []
        for item in items:
            item = str(item)
            lowered = item.lower()
            code = "other"
            if any(k in lowered for k in ("login_required", "paywall", "bot_challenge")):
                code = "login_required"
            elif any(k in lowered for k in ("not_found", "http_404", "no_content")):
                code = "not_found"
            elif any(k in lowered for k in ("outdated", "newer_version", "version_specific")):
                code = "outdated"
            elif any(k in lowered for k in ("injection", "invisible_characters")):
                code = "injection"
            elif any(k in lowered for k in ("partial", "chart_", "outline_truncated", "pdf_layout")):
                code = "partial"
            output.append({
                "code": code,
                "detail": item[:300]
            })
        return output

    @app.middleware("http")
    async def benchmark(request, call_next):

        path = request.url.path
        if request.method != "POST" or path not in (
            "/find", "/inspect", "/open"
        ):
            return await call_next(request)

        try:
            body = await request.json()
        except Exception:
            return await call_next(request)

        if not isinstance(body, dict):
            return await call_next(request)

        if "contract" not in body:
            return await call_next(request)

        if body["contract"] != "agent-search/1":
            return error("unsupported", "Unknown contract")

        account = body.get("account")
        source = body.get("source")
        if account is not None and not isinstance(account, dict):
            return error("unsupported", "Invalid account")
        if source is not None and not isinstance(source, dict):
            return error("unsupported", "Invalid source")

        print(
            "[BENCHMARK]",
            "endpoint=" + path,
            "source=" + str(bool(source)),
            "account=" + str(bool(account)),
            flush=True
        )

        try:
            if path == "/find":
                query = body["query"]
                role = resolve_role(body.get("role")) or "general"
                if not isinstance(query, str) or not query.strip():
                    return error("unsupported", "Invalid query")

                fresh = body.get("freshness")
                days = fresh.get("max_age_days") if fresh else None
                if days is not None and (type(days) is not int or days < 0):
                    return error("unsupported", "Invalid freshness window")
                window = "any" if days is None or days > 365 else (
                    "day" if days <= 1 else "week" if days <= 7 else
                    "month" if days <= 31 else "year"
                )

                result = await app.state.search.find(
                    query=query,
                    role=role,
                    freshness=window,
                    max_age_days=days,
                    accuracy=True,
                    source=source,
                    account=account,
                )

                results = []

                for r in result["results"][:10]:
                    stamp = r.get("published_or_updated_date")

                    if days is not None and stamp:
                        age = (date.today() -
                               date.fromisoformat(stamp)).days
                        if age > days:
                            continue

                    trust = r.get("trust_score")

                    results.append({
                        "url": r["url"],
                        "title": r["title"],
                        "date": stamp,
                        "trust": trust if trust is not None else 0.5,
                        "why": r["reason"][:300]
                    })

                return JSONResponse({"results": results})

            if path == "/inspect":
                result = await app.state.reader.inspect(
                    url=body["url"],
                    query=body["query"],
                    account=account,
                    limit=48,
                )

                outline = [{
                    "slice_id": s["slice_id"],
                    "kind": s["kind"],
                    "title": s["heading"],
                    "tokens": s["estimated_tokens"]
                } for s in result["outline"]]

                recommended = result.get("recommended_slice_id")
                outline.sort(
                    key=lambda s: s["slice_id"] != recommended
                )
                outline = outline[:200]
                mapped_warnings = warnings(result.get("warnings", []))
                payload = {"outline": outline, "warnings": mapped_warnings}
                while len(outline) > 1 and len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) > 64000:
                    outline = outline[:-max(1, len(outline) // 5)]
                    payload = {"outline": outline, "warnings": mapped_warnings}

                return JSONResponse(payload)

            result = await app.state.reader.open(
                url=body["url"],
                slice_id=body["slice_id"],
                account=account,
            )

            return JSONResponse({
                "slice_id": result["slice_id"],
                "kind": result["kind"],
                "content": result["text"],
                "date": result.get("date"),
                "warnings": warnings(result.get("warnings", []))
            })

        except Refused as exc:
            detail = str(exc)
            code = "blocked"

            if "missing" in detail or "404" in detail:
                code = "not_found"

            return error(code, detail)

        except (KeyError, TypeError, ValueError, AttributeError):
            return error("unsupported", "Invalid request")

        except Exception:
            logging.exception("Benchmark failure")
            return error("internal", "Engine request failed")
