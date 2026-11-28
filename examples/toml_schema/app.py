from __future__ import annotations

import asyncio

from record import belongs_to, has_many, table
from record.fields import Increment, Primary


@table
class User:
    email: str
    active: bool = True
    id: Primary[int] = Increment()

    @has_many
    async def posts(self) -> list[Post]:
        # Same as has_many(Post, via="user_id")
        pass


@table
class Post:
    user_id: int
    title: str
    id: Primary[int] = Increment()

    @belongs_to
    async def user(self) -> User:
        pass


async def main():
    # The quickstart applies schema.toml before this app saves its first row.
    user = User(email="ada@example.com")
    await user.save()

    ada = await User.find(user.id)
    print(ada.email)


if __name__ == "__main__":
    asyncio.run(main())
