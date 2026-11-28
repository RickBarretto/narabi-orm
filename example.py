from __future__ import annotations

import asyncio

from record import belongs_to, has_many, record
from record.fields import AutoIncrement, Primary


@record
class User:
    email: str
    active: bool = True
    id: Primary[int] = AutoIncrement()

    @has_many
    async def posts(self) -> list[Post]:
        # Same as has_many(Post, via="user_id")
        pass


@record
class Post:
    user_id: int
    title: str
    id: Primary[int] = AutoIncrement()

    @belongs_to
    async def user(self) -> User:
        # Same as belongs_to(User, via="user_id")
        pass


async def main():
    user = User(email="ada@example.com")
    await user.save()

    ada = await User.find(user.id)
    print(ada.email)


if __name__ == "__main__":
    asyncio.run(main())
