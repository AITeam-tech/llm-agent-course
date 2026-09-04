"""应用允许持久化的长期记忆类别。"""

from __future__ import annotations


MEMORY_KEY_DESCRIPTIONS = {
    "preference.user.salutation": "用户希望被如何称呼",
    "preference.communication.language": "用户偏好的沟通语言",
    "preference.communication.style": "用户偏好的沟通风格，例如简洁或详细",
    "preference.clothing.color": "用户喜欢或不喜欢的服装颜色，可同时保存多项",
    "preference.clothing.top.size": "用户当前常用的上衣尺码",
    "preference.clothing.bottom.size": "用户当前常用的下装尺码",
    "preference.shoes.size": "用户当前常用的鞋码",
    "preference.clothing.style": "用户喜欢或不喜欢的服装风格，可同时保存多项",
    "preference.clothing.fit": "用户偏好的服装版型，例如宽松或修身",
    "preference.clothing.material": "用户喜欢或不喜欢的服装材质，可同时保存多项",
    "preference.food.category": "用户喜欢或不喜欢的食物集合，可同时保存多项",
    "preference.food.taste": "用户偏好的整体口味，例如清淡或偏甜",
    "preference.food.spicy": "用户对辣味的稳定偏好",
    "preference.sports.activity": "用户喜欢或不喜欢的体育活动，可同时保存多项",
    "preference.hobby.activity": "用户喜欢或不喜欢的其他兴趣爱好，可同时保存多项",
    "preference.product.brand": "用户喜欢或不喜欢的商品品牌，可同时保存多项",
    "preference.product.category": "用户关注或不关注的商品类别，可同时保存多项",
    "preference.price.range": "用户跨商品类别的总体预算范围，不保存单个品类预算",
    "preference.delivery.method": "用户稳定的配送或取件方式偏好",
    "preference.delivery.time_window": "用户偏好的收货时间段",
    "preference.packaging.style": "用户对商品包装方式的偏好",
}

COLLECTION_MEMORY_KEYS = frozenset(
    {
        "preference.clothing.color",
        "preference.clothing.style",
        "preference.clothing.material",
        "preference.food.category",
        "preference.sports.activity",
        "preference.hobby.activity",
        "preference.product.brand",
        "preference.product.category",
    }
)

# 存量数据仍可读取，但候选提取 Prompt 不再向模型提供这些含义过宽的旧 Key。
DEPRECATED_MEMORY_KEYS = frozenset({"preference.clothing.size"})
ACTIVE_MEMORY_KEYS = frozenset(MEMORY_KEY_DESCRIPTIONS)
ALLOWED_MEMORY_KEYS = ACTIVE_MEMORY_KEYS | DEPRECATED_MEMORY_KEYS


COLLECTION_TEXT_LABELS = {
    "preference.clothing.color": ("喜欢的服装颜色是", "不喜欢的服装颜色是"),
    "preference.clothing.style": ("喜欢的服装风格是", "不喜欢的服装风格是"),
    "preference.clothing.material": ("喜欢的服装材质是", "不喜欢的服装材质是"),
    "preference.food.category": ("喜欢吃", "不喜欢吃"),
    "preference.sports.activity": ("喜欢的体育活动是", "不喜欢的体育活动是"),
    "preference.hobby.activity": ("喜欢的兴趣爱好是", "不喜欢的兴趣爱好是"),
    "preference.product.brand": ("喜欢的商品品牌是", "不喜欢的商品品牌是"),
    "preference.product.category": ("关注的商品类别是", "不关注的商品类别是"),
}


MEMORY_TEXT_TEMPLATES = {
    "preference.user.salutation": "用户希望被称呼为{value}",
    "preference.communication.language": "用户偏好的沟通语言是{value}",
    "preference.communication.style": "用户偏好的沟通风格是{value}",
    "preference.clothing.color": "用户的服装颜色偏好是{value}",
    "preference.clothing.size": "用户的服装尺码偏好是 {value}",
    "preference.clothing.top.size": "用户的上衣尺码是 {value}",
    "preference.clothing.bottom.size": "用户的下装尺码是 {value}",
    "preference.shoes.size": "用户的鞋码是 {value}",
    "preference.clothing.style": "用户偏好的服装风格是{value}",
    "preference.clothing.fit": "用户偏好的服装版型是{value}",
    "preference.clothing.material": "用户偏好的服装材质是{value}",
    "preference.food.category": "用户的食物类别偏好是{value}",
    "preference.food.taste": "用户的整体口味偏好是{value}",
    "preference.food.spicy": "用户的辣味偏好是{value}",
    "preference.sports.activity": "用户喜欢的体育活动是{value}",
    "preference.hobby.activity": "用户的兴趣爱好是{value}",
    "preference.product.brand": "用户偏好的商品品牌是{value}",
    "preference.product.category": "用户关注的商品类别是{value}",
    "preference.price.range": "用户通常接受的价格范围是{value}",
    "preference.delivery.method": "用户的配送或取件偏好是{value}",
    "preference.delivery.time_window": "用户偏好的收货时间段是{value}",
    "preference.packaging.style": "用户偏好的商品包装方式是{value}",
}
