# Traductor de Jergas Colombianas

Prototipo web con frontend en HTML, CSS y JavaScript, enlazado con un backend en Python. Traduce jergas colombianas por zona, permite detección automática, interpreta contexto básico y guarda nuevas palabras en una base de datos JSON.

## Como ejecutar

1. Abre esta carpeta en Visual Studio Code.
2. En la terminal ejecuta:

```bash
python backend/app.py
```

3. Abre el navegador en:

```text
http://127.0.0.1:8000
```

Tambien puedes ejecutar `start.bat` en Windows.

## Integracion con Google AI Studio

La llave nunca se guarda ni se envia al navegador. El backend la lee desde variables de entorno o desde un archivo local `.env`.

1. Copia `.env.example` como `.env`.
2. Pega tu llave en `GEMINI_API_KEY`.
3. Opcionalmente cambia `GEMINI_MODEL` si quieres usar otro modelo disponible en Google AI Studio.
4. Reinicia el servidor.

Cuando la llave esta configurada, la interfaz habilita la opcion **Mejorar con IA** y `POST /api/translate` combina el resultado local con Gemini. Si Gemini no responde, la traduccion local sigue funcionando.

## Audio a texto

El dictado usa la Web Speech API del navegador con idioma `es-CO`. Funciona mejor en Chrome o Microsoft Edge y requiere permiso de micrófono. El audio se convierte a texto en el navegador; luego el texto se envía al backend Python para traducirlo.

## Estructura

```text
traductor-jergas-colombianas/
  backend/
    app.py              Servidor HTTP y API local
    gemini_client.py    Integracion segura con Google AI Studio
    translator.py       Motor de traducción, contexto y diccionario
  data/
    slang_db.json       Base de datos editable de jergas
  frontend/
    index.html          Interfaz principal
    css/styles.css      Estilos
    js/app.js           Logica del navegador y audio
  .vscode/tasks.json    Tarea para iniciar desde VS Code
  .env.example          Plantilla local para la API key
  start.bat             Arranque rapido en Windows
```

## API principal

- `GET /api/health`: estado y zonas disponibles.
- `GET /api/dictionary?zone=paisa&q=parce`: consulta diccionario.
- `POST /api/translate`: traduce texto.
- `POST /api/terms`: agrega una jerga nueva a `data/slang_db.json`.
- `GET /api/ai/status`: informa si Gemini esta configurado.
- `POST /api/ai/suggest-terms`: devuelve sugerencias de nuevas entradas para revision humana.

Ejemplo de traduccion:

```json
{
  "text": "Parce, que chimba ese parche",
  "zone": "auto"
}
```

## Zonas incluidas

- Costeño
- Paisa
- Rolo
- Pastuso
- Caleño
- Llanero
- Detectar automáticamente

Las entradas iniciales son orientativas y se pueden ampliar desde la interfaz o editando `data/slang_db.json`.
