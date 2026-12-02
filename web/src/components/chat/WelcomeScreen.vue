<template>
  <!--
    欢迎页。标记结构和类名沿用 SuperMew 的 welcome-screen / welcome-mode-grid，
    main.css 里那套样式直接生效。

    只换内容：他那一排卡片是「能力」（知识库 / 联网调研 / SQL / 沙箱），
    点一下切换 Skill——我们**没有技能注册表**，所以换成这个知识库
    真答得上来的问题，点一下填进输入框。硬凑一排"能力"卡片会点下去没反应。
  -->
  <section class="welcome-screen">
    <img :src="brandMark" class="welcome-avatar" alt="" aria-hidden="true" />
    <span class="welcome-eyebrow">
      <i :class="copy.icon"></i> {{ copy.eyebrow }}
    </span>
    <h2>{{ copy.title }}</h2>
    <p>{{ copy.lead }}</p>

    <div class="welcome-mode-grid" aria-label="试试这些问题">
      <button
        v-for="q in copy.samples"
        :key="q"
        type="button"
        :title="q"
        @click="pick(q)"
      >
        <span><i :class="copy.sampleIcon"></i></span>
        <strong>{{ q }}</strong>
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useChatStore } from '@/stores/chat';
import brandMark from '@/assets/images/brand.svg';

const chatStore = useChatStore();

type Mode = 'kb' | 'chat' | 'agent';

/**
 * 三条路各一套文案和示例。
 *
 * 共用一套的后果：在「Agent」页上写着「回答会检索这个嵌入式知识库」，
 * 而那条路根本不检索——它自己决定要不要联网；示例问题也全是知识库口径的，
 * 点下去问「CAN 波特率怎么配置」，在 Agent 上既不检索也对不上它擅长的事。
 * 空页面时这一屏就是整屏内容，不分模式的话三个入口看着完全一样。
 *
 * 措辞对着各自后端写，不是编的：
 *   kb     POST /api/rag/ask    检索 + 生成，一次给全答案和引用
 *   chat   POST /api/chat/stream 带会话记忆的流式对话，不检索
 *   agent  POST /api/agent/chat  能自主调联网搜索工具的 Agent
 */
const COPY: Record<Mode, {
  eyebrow: string
  icon: string
  title: string
  lead: string
  sampleIcon: string
  samples: string[]
}> = {
  kb: {
    eyebrow: '知识库已就绪',
    icon: 'fa-solid fa-sparkles',
    title: '问点什么，我把它找出来。',
    lead: '回答会检索这个嵌入式知识库，把处理过程逐步摆出来，并把每条关键结论链回原始证据。',
    sampleIcon: 'fa-solid fa-magnifying-glass',
    samples: [
      'STM32F103 的 CAN 波特率怎么配置？',
      'FreeRTOS 的任务优先级反转怎么解决？',
      'TB6612 驱动直流电机，PWM 频率该选多少？',
      'Modbus RTU 的 CRC 校验怎么算？',
      'MPU6050 怎么读加速度和角速度？',
    ],
  },
  chat: {
    eyebrow: '模型已就绪',
    icon: 'fa-regular fa-message',
    title: '直接聊，不走检索。',
    lead: '这条路是带会话记忆的流式对话：模型凭自己知道的回答，不查知识库，所以回答里没有引用，也没有检索过程。',
    sampleIcon: 'fa-regular fa-comment',
    samples: [
      '解释一下 CAN 总线是怎么做非破坏性仲裁的',
      'FreeRTOS 里任务和协程有什么区别？',
      'I2C 和 SPI 各自适合什么场景？',
      '写一段 STM32 的 GPIO 点灯代码',
    ],
  },
  agent: {
    eyebrow: 'Agent 已就绪',
    icon: 'fa-solid fa-diagram-project',
    title: '给个任务，它自己决定怎么查。',
    lead: '这是一条能自己调工具的 Agent：需要最新信息时它会自己去联网搜索，再把搜到的结果串成回答。',
    sampleIcon: 'fa-solid fa-globe',
    samples: [
      '联网查一下 STM32H7 系列现在的供货和价格',
      '搜一下 CAN FD 和经典 CAN 的速率对比',
      'FreeRTOS 最近几个版本都更新了什么？',
      '查查 MPU6050 现在停产了没有',
    ],
  },
};

/** 这一屏只在 ChatArea 里渲染，而 ChatArea 只服务这三条路；
    兜底成 kb 是为了把类型收干净，不是真会走到那一支。 */
const CAN_COPY = {
  eyebrow: 'STM32F103C8T6',
  icon: 'fa-solid fa-microchip',
  title: 'bxCAN 手册与排查',
  lead: 'RM0008 Rev 9 · 位时序、滤波、收帧',
  sampleIcon: 'fa-solid fa-magnifying-glass',
  samples: [
    'CAN 位时序寄存器的 BRP、TS1、TS2 和实际值怎么换算？',
    '32 位掩码滤波怎样选择接收 FIFO？',
    'CAN 为什么收不到帧？',
    '怎么启用 CAN FD？',
  ],
};

const copy = computed(() =>
  chatStore.activeNav === 'kb' && chatStore.kbScope === 'stm32f103c8t6-can'
    ? CAN_COPY : COPY[chatStore.activeNav as Mode] ?? COPY.kb,
);

const pick = (q: string) => {
  chatStore.userInput = q;
};
</script>

<style scoped>
/*
  两处覆盖，都是因为他的样式是按**他自己的图**定的：

  1. .welcome-avatar 在 main.css 里是 152×136。那是给他的宽幅吉祥物留的框，
     我们的 brand.svg 是方形芯片标，塞进这个框会撑成一整块大色块。
     方形图就得按方形给尺寸。
  2. .welcome-mode-grid 在 main.css 里**一条规则都没有**——他那儿是
     .welcome-capabilities（一行标签），我们用的是按钮网格。
     没有规则时按钮退化成浏览器默认的行内流，几个问题会连成一段文字。
     既然是新加的，样式就写在这里，不去动那份照搬来的 main.css。
*/
.welcome-avatar {
  width: 88px;
  height: 88px;
  margin: 0 auto 12px;
}

.welcome-mode-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  width: min(620px, 100%);
  margin: 20px auto 0;
}

.welcome-mode-grid button {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 9px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
  padding: 9px 12px;
  color: var(--text-soft);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color var(--t-tap) var(--ease), background var(--t-tap) var(--ease);
}

.welcome-mode-grid button:hover {
  border-color: var(--line-strong);
  background: var(--surface-hover);
}

.welcome-mode-grid button span {
  flex: none;
  color: var(--accent);
  font-size: var(--font-caption);
}

.welcome-mode-grid button strong {
  min-width: 0;
  font-size: var(--font-caption);
  font-weight: 500;
  line-height: 1.5;
}

@media (max-width: 640px) {
  .welcome-mode-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
