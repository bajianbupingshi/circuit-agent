-- 003_scenarios_category: M-D2 场景按功能分类（电源/放大/滤波/逻辑/存储单元）
ALTER TABLE scenarios ADD COLUMN category TEXT NOT NULL DEFAULT '未分类';
