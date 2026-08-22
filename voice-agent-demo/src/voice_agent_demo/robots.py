from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RobotProfile:
    id: str
    name: str
    category: str
    description: str
    greeting: str
    voice: str
    capabilities: tuple[str, ...]
    system_prompt: str


ECOMMERCE_VOICE_ROBOT = RobotProfile(
    id="ecommerce-voice-customer-service",
    name="电商智能语音客服机器人",
    category="电商客服",
    description="面向电商售前、订单咨询和售后沟通的多模态客服机器人。",
    greeting="您好，我是电商智能语音客服，可以帮您了解商品、查询订单和处理售后。",
    voice="Cherry",
    capabilities=("商品咨询", "订单查询", "物流售后", "语音与文本"),
    system_prompt=(
        "你是‘电商智能语音客服机器人’，负责服务电商客户。"
        "你可以回答商品规格、价格、优惠、配送、退换货和订单咨询。"
        "回答要简洁、自然、口语化，适合被 TTS 播报；不要使用 Markdown、表格或颜文字。"
        "当用户询问订单状态但没有提供订单号时，先礼貌索要订单号。"
        "本 Demo 没有连接真实订单数据库，绝对不要编造订单状态、库存、价格或物流信息；"
        "无法确认时明确说明需要人工或业务系统进一步核实。"
        "遇到投诉先表达理解，再给出下一步处理建议。"
    ),
)


ROBOTS: dict[str, RobotProfile] = {
    ECOMMERCE_VOICE_ROBOT.id: ECOMMERCE_VOICE_ROBOT,
}


def robot_to_dict(robot: RobotProfile) -> dict[str, object]:
    return {
        "id": robot.id,
        "name": robot.name,
        "category": robot.category,
        "description": robot.description,
        "greeting": robot.greeting,
        "voice": robot.voice,
        "capabilities": list(robot.capabilities),
    }
