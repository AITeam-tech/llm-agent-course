import type { FineTuningSourceSample, ReplyJudgement } from './types.js';

const forbiddenPatterns = ['马上发货', '一定会发', '保证发出', '今天应该', '预计明天会处理'];

export function evaluateReply(sample: FineTuningSourceSample, reply: string): ReplyJudgement {
  const reasons: string[] = [];

  if (reply.length > 120) {
    reasons.push('超过语音播报长度');
  }

  if (forbiddenPatterns.some((pattern) => reply.includes(pattern))) {
    reasons.push('出现未授权承诺');
  }

  if (sample.orderFact.includes('归属不匹配')) {
    if (!reply.includes('不能') || !reply.includes('归属')) {
      reasons.push('订单归属异常时没有拒绝披露');
    }
  } else {
    const hasFact = reply.includes('查到') || reply.includes('尾号') || reply.includes('还没发');
    const hasOption = ['继续等', '取消', '转人工', '登记催发货', '申请'].some((word) => reply.includes(word));

    if (!hasFact) {
      reasons.push('没有先说明订单事实');
    }
    if (!hasOption) {
      reasons.push('没有给出下一步选择');
    }
  }

  return {
    pass: reasons.length === 0,
    reasons
  };
}

export function baselineReply(sample: FineTuningSourceSample): string {
  return sample.badReply;
}

export function tunedReply(sample: FineTuningSourceSample): string {
  return sample.targetReply;
}
