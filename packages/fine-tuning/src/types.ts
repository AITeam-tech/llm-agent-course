export type FineTuningSourceSample = {
  id: string;
  userText: string;
  asrNote: string;
  orderFact: string;
  policy: string;
  badReply: string;
  targetReply: string;
};

export type ChatMessage = {
  role: 'system' | 'user' | 'assistant';
  content: string;
};

export type BailianSftRecord = {
  messages: ChatMessage[];
};

export type EvaluationRow = {
  id: string;
  prompt: string;
  completion: string;
};

export type ReplyJudgement = {
  pass: boolean;
  reasons: string[];
};
