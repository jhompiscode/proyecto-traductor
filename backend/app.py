from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# Asegurar que podemos importar módulos hermanos
_backend_dir = Path(__file__).parent
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from gemini_client import (
    GeminiClientError,
    enhance_translation_with_ai,
    get_ai_status,
    suggest_dictionary_terms,
)
from translator import add_term, get_zones, list_dictionary, load_database, save_database, translate_text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATABASE_PATH = PROJECT_ROOT / "data" / "slang_db.json"


class SlangTranslatorHandler(BaseHTTPRequestHandler):
    server_version = "JergaColombianaHTTP/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)

        if parsed.path == "/api/health":
            database = load_database(DATABASE_PATH)
            self._send_json(
                {
                    "status": "ok",
                    "zones": get_zones(database),
                    "terms": len(database.get("terms", [])),
                    "ai": get_ai_status(),
                }
            )
            return

        if parsed.path == "/api/ai/status":
            self._send_json(get_ai_status())
            return

        if parsed.path == "/api/dictionary":
            query = parse_qs(parsed.query)
            zone = query.get("zone", ["all"])[0]
            search = query.get("q", [""])[0]
            database = load_database(DATABASE_PATH)
            self._send_json(
                {
                    "zone": zone,
                    "query": search,
                    "terms": list_dictionary(database, zone=zone, query=search),
                }
            )
            return

        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)

        if parsed.path == "/api/translate":
            payload = self._read_json()
            database = load_database(DATABASE_PATH)
            result = translate_text(
                text=str(payload.get("text", "")),
                selected_zone=str(payload.get("zone", "auto")),
                database=database,
            )
            use_ai = bool(payload.get("useAI", True))
            ai_status = get_ai_status()
            if use_ai and ai_status["configured"]:
                try:
                    result = enhance_translation_with_ai(
                        text=str(payload.get("text", "")),
                        selected_zone=str(payload.get("zone", "auto")),
                        local_result=result,
                        database=database,
                    )
                except GeminiClientError as error:
                    result["ai"] = {
                        **ai_status,
                        "used": False,
                        "error": str(error),
                    }
                    result.setdefault("notes", []).append(
                        "La traduccion local funciono, pero Gemini no respondio correctamente."
                    )
            else:
                result["ai"] = {**ai_status, "used": False}
            self._send_json(result)
            return

        if parsed.path == "/api/ai/suggest-terms":
            payload = self._read_json()
            database = load_database(DATABASE_PATH)
            local_result = translate_text(
                text=str(payload.get("text", "")),
                selected_zone=str(payload.get("zone", "auto")),
                database=database,
            )
            ai_status = get_ai_status()
            if not ai_status["configured"]:
                self._send_json(
                    {"error": "Configura GEMINI_API_KEY o GOOGLE_API_KEY para usar Gemini."},
                    status=400,
                )
                return
            try:
                suggestions = suggest_dictionary_terms(
                    text=str(payload.get("text", "")),
                    selected_zone=str(payload.get("zone", "auto")),
                    local_result=local_result,
                    database=database,
                )
            except GeminiClientError as error:
                self._send_json({"error": str(error)}, status=502)
                return

            self._send_json({"suggestedTerms": suggestions, "ai": {**ai_status, "used": True}})
            return

        if parsed.path == "/api/terms":
            payload = self._read_json()
            database = load_database(DATABASE_PATH)
            try:
                term = add_term(database, payload)
            except ValueError as error:
                self._send_json({"error": str(error)}, status=400)
                return

            save_database(DATABASE_PATH, database)
            self._send_json({"term": term, "terms": len(database.get("terms", []))}, status=201)
            return

        self._send_json({"error": "Ruta no encontrada."}, status=404)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, request_path: str) -> None:
        relative_path = "index.html" if request_path in ("", "/") else request_path.lstrip("/")
        if relative_path.startswith("frontend/"):
            relative_path = relative_path.removeprefix("frontend/")

        file_path = (FRONTEND_DIR / relative_path).resolve()
        try:
            file_path.relative_to(FRONTEND_DIR.resolve())
        except ValueError:
            self._send_json({"error": "Acceso no permitido."}, status=403)
            return

        if not file_path.exists() or file_path.is_dir():
            self._send_json({"error": "Archivo no encontrado."}, status=404)
            return

        content = file_path.read_bytes()
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        if file_path.suffix == ".js":
            content_type = "text/javascript"

        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor local del traductor de jergas colombianas.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()

    try:
        server = ThreadingHTTPServer((args.host, args.port), SlangTranslatorHandler)
        print(f"Traductor de jergas listo en http://{args.host}:{args.port}")
        print("Presiona Ctrl+C para detener el servidor.")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    except Exception as e:
        print(f"Error al iniciar el servidor: {e}")
        import traceback
        traceback.print_exc()
    finally:
        try:
            server.server_close()
        except:
            pass


if __name__ == "__main__":
    main()
