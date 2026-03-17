# Temporary Audio Link Host

API simples em FastAPI para receber audio em base64 e servir por link temporario.

## Subir com Docker
```
docker compose up --build
```

## Endpoints

POST `/upload`
```
{
  "base64_data": "<BASE64_DO_AUDIO>",
  "filename": "audio.mp3",
  "content_type": "audio/mpeg"
}
```

Resposta:
```
{
  "url": "http://localhost:8000/files/<token>",
  "expires_in": 120
}
```

GET `/files/{token}`

O arquivo continua disponivel ate expirar pelo TTL configurado.
