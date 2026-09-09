import { ArrowDown, ArrowRight, ChartNoAxesColumnIncreasing, Search, UsersRound } from "lucide-react";

export function GrowthDiagram() {
  return <div className="growth-diagram" role="img" aria-label="제품 URL을 운영팀이 검토하고 사용자를 연결해 성장 실험을 진행합니다.">
    <div className="diagram-url">https://your-product.com</div>
    <div className="diagram-connector"><ArrowDown size={16} /></div>
    <div className="diagram-flow">
      <div className="diagram-node"><div><Search /></div><span>검토<br />(운영팀)</span></div>
      <ArrowRight className="flow-arrow" />
      <div className="diagram-node"><div><UsersRound /></div><span>사용자 연결</span></div>
      <ArrowRight className="flow-arrow" />
      <div className="diagram-node"><div><ChartNoAxesColumnIncreasing /></div><span>성장 실험</span></div>
      <ArrowRight className="flow-arrow" />
      <div className="growth-dots">{[0, 1, 2, 3].map(i => <i key={i} />)}</div>
    </div>
  </div>;
}
