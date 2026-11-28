# Use Actum with FastAPI

Run the [standalone example](../README.md#run-the-example) to populate the
development database. Then install FastAPI and Uvicorn in the same environment.

```sh
pip install fastapi uvicorn
```

Save the example below as `fastapi_app.py` in the repository root, alongside
`example.py`. The app reads `records.toml` at startup and each database
operation closes its connection when it finishes.

```python
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from example import Users
from record import Database


@asynccontextmanager
async def lifespan(app: FastAPI):
    database = Database.from_config()
    await database.execute("SELECT 1", fetch=True)
    app.state.database = database
    try:
        yield
    finally:
        del app.state.database  # Connections close at the end of each operation.


app = FastAPI(lifespan=lifespan)


class UserResponse(BaseModel):
    id: int
    email: str
    active: bool


@app.get("/users/{user_id}", response_model=UserResponse)
async def find_user(user_id: int, request: Request):
    user = await Users.find(user_id, db=request.app.state.database)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return UserResponse(id=user.id, email=user.email, active=user.active)
```

Start the app from the repository root and request the user created by the
standalone example.

```sh
uvicorn fastapi_app:app
```

```sh
curl http://127.0.0.1:8000/users/1
```
