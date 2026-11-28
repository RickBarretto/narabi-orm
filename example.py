import asyncio

from record import belongs_to, has_many, record
from record.fields import AutoIncrement, Primary


@record
class Users:
    email: str
    active: bool = True
    id: Primary[int] = AutoIncrement()


@record
class Posts:
    user_id: int
    title: str
    id: Primary[int] = AutoIncrement()

    user = belongs_to(Users, foreign_key="user_id")


Users.posts = has_many(Posts, foreign_key="user_id")


async def main():
    user = Users(email="ada@example.com")
    await user.save()

    ada = await Users.find(user.id)
    print(ada.email)


if __name__ == "__main__":
    asyncio.run(main())
