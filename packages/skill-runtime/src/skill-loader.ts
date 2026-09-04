import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';

export type SkillManifest = {
  name: string;
  raw: string;
  triggers: string[];
  requiredTools: string[];
};

export async function loadUnshippedOrderSkill(): Promise<SkillManifest> {
  const raw = await readFile(resolve('packages/skills/unshipped-order-sop/SKILL.md'), 'utf8');

  return {
    name: 'unshipped-order-sop',
    raw,
    triggers: ['未发货', '还没发货', '催发货', '最晚发货', '不想等了'],
    requiredTools: ['query_order', 'evaluate_unshipped_order', 'create_service_ticket']
  };
}

export function shouldLoadUnshippedOrderSkill(userText: string, skill: SkillManifest): boolean {
  return skill.triggers.some((trigger) => userText.includes(trigger));
}
