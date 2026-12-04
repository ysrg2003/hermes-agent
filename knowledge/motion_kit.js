(function(){var d=document,r=d.documentElement,rm=matchMedia("(prefers-reduced-motion:reduce)").matches;
var n=d.querySelector(".nav"),L=[].slice.call(d.querySelectorAll(".links a[href^='#']")),S=0;
addEventListener("scroll",function(){if(!S){S=1;requestAnimationFrame(function(){S=0;n&&n.classList.toggle("sc",scrollY>12)})}},{passive:true});
d.addEventListener("pointerdown",function(e){var b=e.target.closest&&e.target.closest(".btn");if(!b)return;var k=b.getBoundingClientRect();b.style.setProperty("--x",(e.clientX-k.left)+"px");b.style.setProperty("--y",(e.clientY-k.top)+"px")});
if(!window.IntersectionObserver)return;
if(L.length){var m={};L.forEach(function(a){m[a.getAttribute("href").slice(1)]=a});
var io2=new IntersectionObserver(function(e){e.forEach(function(x){if(x.isIntersecting){L.forEach(function(a){a.classList.remove("on")});var a=m[x.target.id];a&&a.classList.add("on")}})},{rootMargin:"-40% 0px -55% 0px"});
Object.keys(m).forEach(function(id){var s=d.getElementById(id);s&&io2.observe(s)})}
if(rm)return;
var io3=new IntersectionObserver(function(e){e.forEach(function(x){if(!x.isIntersecting)return;io3.unobserve(x.target);var el=x.target,to=+el.dataset.count,t0=0,dur=1100;
function f(t){t0=t0||t;var p=Math.min((t-t0)/dur,1);el.textContent=Math.round(to*(1-Math.pow(1-p,3)));if(p<1)requestAnimationFrame(f)}requestAnimationFrame(f)})},{threshold:.6});
[].slice.call(d.querySelectorAll("[data-count]")).forEach(function(el){el.style.fontVariantNumeric="tabular-nums";io3.observe(el)})})();
