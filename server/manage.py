import argparse
import getpass
import re

from server.store import add_user, transaction


def main():
    p = argparse.ArgumentParser()
    p.add_argument("login")
    p.add_argument("name")
    args = p.parse_args()
    if (
        not re.fullmatch("[a-z0-9._-]{3,40}", args.login)
        or not 1 <= len(args.name.strip()) <= 40
    ):
        p.error("账号格式错误")
    pw = getpass.getpass("密码（至少 12 字符）: ")
    if not 12 <= len(pw) <= 128 or pw != getpass.getpass("确认密码: "):
        p.error("密码长度不符或两次输入不一致")
    with transaction() as c:
        print(add_user(c, args.login, args.name, pw))


if __name__ == "__main__":
    main()
