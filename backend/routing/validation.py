import ipaddress
import re

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

key_validator = RegexValidator(
    r"\A[a-z][a-z0-9-]{0,39}\Z", "使用小写字母、数字和短横线，以字母开头。"
)
target_validator = RegexValidator(
    r"\A[^\x00-\x1f,\x7f]+\Z", "策略组名称不能包含逗号或控制字符。"
)
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def domain(value):
    value = value.strip().removesuffix(".")
    try:
        value = value.encode("idna").decode("ascii").lower()
    except UnicodeError as error:
        raise ValidationError("域名编码无效。") from error
    if len(value) > 253 or not all(LABEL.fullmatch(part) for part in value.split(".")):
        raise ValidationError("只填域名，如 example.com，不要带协议、路径或通配符。")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise ValidationError("IP 地址请使用 IP 网段类型。")


def normalize(kind, value):
    value = value.strip()
    if kind in ("DOMAIN", "DOMAIN-SUFFIX"):
        return domain(value)
    if kind == "DOMAIN-KEYWORD":
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", value):
            raise ValidationError("关键词仅支持英文、数字、点、下划线和短横线。")
        return value.lower()
    if kind in ("IP-CIDR", "IP-CIDR6"):
        try:
            network = ipaddress.ip_network(value, strict=True)
            if "/" not in value or network.version != (4 if kind == "IP-CIDR" else 6):
                raise ValueError
        except ValueError as error:
            raise ValidationError("请填写对应类型的网络地址和掩码，如 192.168.0.0/16。") from error
        return network.with_prefixlen
    raise ValidationError("不支持此规则类型。")
