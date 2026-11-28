# Use Actum with FastAPI

Run the [standalone example](../README.md#run-the-example) to populate the
development database. Then install FastAPI and Uvicorn in the same environment.

```sh
pip install fastapi uvicorn
```

Save the example below as `fastapi_app.py` in the repository root, alongside
`example.py`. Actum reads `records.toml` on the first
lookup and closes the connection when the lookup finishes.

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from example import User

app = FastAPI()


class UserResponse(BaseModel):
    id: int
    email: str
    active: bool


@app.get("/users/{user_id}", response_model=UserResponse)
async def find_user(user_id: int):
    user = await User.find(user_id)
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
