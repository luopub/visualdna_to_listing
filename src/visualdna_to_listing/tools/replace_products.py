"""
产品图片批量替换工具
根据JSON配置文件，使用ImageClient进行产品图片的批量替换
"""

import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict
import urllib.request

from PIL import Image

# 导入ImageClient
try:
    from .utils import save_image_from_url
    # from .hunyuan_image import HunyuanImageClient as ImageClient
    from .lk666_image import Lk666ImageClient as ImageClient
except ImportError:
    # from hunyuan_image import HunyuanImageClient as ImageClient
    from lk666_image import Lk666ImageClient as ImageClient
    from utils import save_image_from_url

# 导入 VSCode 任务栏提示
try:
    from .vscode_anim import _TerminalTaskbarIndicator, is_running_in_terminal
except ImportError:
    from vscode_anim import _TerminalTaskbarIndicator, is_running_in_terminal


def beep(failed: bool = False) -> None:
    """
    任务结束时发出提示音

    Args:
        failed: True 时使用错误提示音，False 时使用普通提示音
    """
    try:
        import winsound
    except ImportError:
        # 非 Windows 平台：终端响铃
        print("\a", end="", flush=True)
        return

    try:
        winsound.MessageBeep(winsound.MB_ICONHAND if failed else winsound.MB_ICONASTERISK)
    except Exception:
        print("\a", end="", flush=True)


def load_json_config(json_path: str) -> Dict[str, Any]:
    """
    加载JSON配置文件

    Args:
        json_path: JSON文件路径

    Returns:
        JSON配置字典

    Raises:
        Exception: 文件不存在或解析失败时抛出异常
    """
    path = Path(json_path)
    if not path.exists():
        raise FileNotFoundError(f"配置文件不存在: {json_path}")

    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def process_replace_task(task: Dict[str, str], client: ImageClient, index: int, total: int) -> bool:
    """
    处理单个图片替换任务

    Args:
        task: 任务配置字典
        client: ImageClient实例
        index: 当前任务索引
        total: 总任务数

    Returns:
        是否处理成功
    """
    name = task.get("名称", f"任务{index + 1}")
    prompt = task.get("提示词", "")
    original_file = task.get("原始图片", "")
    new_product_raw = task.get("新产品图", "")
    output_file = task.get("输出文件", "")

    # 兼容新旧格式：旧格式为字符串，新格式为列表
    if isinstance(new_product_raw, list):
        new_product_images = new_product_raw
    elif isinstance(new_product_raw, str) and new_product_raw.strip():
        new_product_images = [new_product_raw.strip()]
    else:
        new_product_images = []

    print(f"\n[{index + 1}/{total}] 处理: {name}")
    print(f"  提示词: {prompt}")
    print(f"  原始图片: {original_file}")
    print(f"  新产品图: {new_product_images}")
    print(f"  输出文件: {output_file}")

    # 验证输入文件（允许其中之一为空，但不允许同时为空）
    original_exists = original_file and Path(original_file).exists()
    # 检查新产品图列表中哪些文件存在
    valid_new_products = [p for p in new_product_images if Path(p).exists()]
    missing_new_products = [p for p in new_product_images if not Path(p).exists()]
    new_product_exists = len(valid_new_products) > 0

    if not original_exists and not new_product_exists:
        print(f"  错误: 原始图片和新产品图不能同时为空")
        return False

    if original_file and not original_exists:
        print(f"  错误: 原始图片不存在: {original_file}")
        return False

    if missing_new_products:
        print(f"  错误: 以下新产品图不存在: {missing_new_products}")
        return False

    try:
        # 构建垫图列表（只添加存在的图片）
        images = []
        if original_exists:
            images.append(original_file)
        if new_product_exists:
            images.extend(valid_new_products)

        # 调用混元生图API
        # 将原始图片和新产品图作为垫图传入（允许其中之一为空）
        result = client.generate_image_intern(
            # model="gemini-3.1-flash-image-preview",
            prompt=prompt,
            resolution="1024:1024",
            images=images,  # 垫图：原始场景图 + 新产品图（允许其中之一为空）
            logo_add=0,  # 不添加水印
            revise=1,    # 开启提示词改写
            poll_interval=2,
            max_retries=60
        )

        if result.is_completed and result.image_urls:
            # 下载生成的图片
            saved_path = save_image_from_url(result.image_urls[0], str(Path(output_file).parent), Path(output_file).stem)
            print(f"  图片已保存: {saved_path}")

            # 如果是 PNG 文件，转换为 JPG 并删除原始图片
            saved_path_obj = Path(saved_path)
            if saved_path_obj.suffix.lower() == '.png':
                jpg_path = saved_path_obj.with_suffix('.jpg')
                try:
                    with Image.open(saved_path_obj) as img:
                        # 转换为 RGB 模式（JPG 不支持透明度）
                        if img.mode in ('RGBA', 'LA', 'P'):
                            rgb_img = Image.new('RGB', img.size, (255, 255, 255))
                            rgb_img.paste(img, mask=img.split()[-1] if img.mode == 'RGBA' else None)
                            img = rgb_img
                        else:
                            img = img.convert('RGB')
                        img.save(jpg_path, 'JPEG', quality=95)
                    # 删除原始 PNG 文件
                    saved_path_obj.unlink()
                    print(f"  已转换为 JPG: {jpg_path}")
                except Exception as e:
                    print(f"  转换 JPG 失败: {e}")

            return True
        else:
            print(f"  生成失败: {result.error_msg or '未知错误'}")
            return False

    except Exception as e:
        print(f"  处理异常: {e}")
        return False


def main():
    """主函数"""
    print("=" * 60)
    print("产品图片批量替换工具")
    print("=" * 60)

    # 提示用户输入JSON文件路径
    json_path = input("\n请输入JSON配置文件路径: ").strip()

    # 移除可能的引号
    json_path = re.sub("(^')|('$)|(^\")|(\"$)", '', json_path)

    if not json_path or not json_path.endswith(".json") or not Path(json_path).exists():
        print("错误: 未输入文件路径或文件不存在，请提供有效的JSON文件路径")
        sys.exit(1)

    flasher = _TerminalTaskbarIndicator()

    try:
        # 加载配置
        print(f"\n正在加载配置文件: {json_path}")
        config = load_json_config(json_path)

        # 获取图片替换任务列表
        tasks = config.get("图片替换", [])

        if not tasks:
            print("错误: 配置文件中未找到'图片替换'任务列表")
            sys.exit(1)

        print(f"找到 {len(tasks)} 个替换任务")

        # 获取第一个任务的输出目录并让用户确认
        first_output_file = tasks[0].get("输出文件", "")
        if first_output_file:
            first_output_dir = str(Path(first_output_file).parent)
            print("\n" + "-" * 60)
            print(f"输出目录: {first_output_dir}")
            print("-" * 60)
            confirm = input("请确认输出目录是否正确 (y/n): ").strip().lower()
            if confirm != 'y':
                print("用户取消操作，程序退出。")
                sys.exit(0)
        else:
            print("错误: 第一个任务未指定输出文件")
            sys.exit(1)

        # 开始处理前，在终端（VSCode / Windows Terminal / cmd / PowerShell）中运行时显示任务栏动画
        if is_running_in_terminal():
            flasher.start()
        else:
            print("\n未检测到终端运行环境，跳过任务栏动画提示")

        # 初始化ImageClient
        print("\n初始化混元生图客户端...")
        client = ImageClient()

        # 处理每个任务
        success_count = 0
        fail_count = 0

        for i, task in enumerate(tasks):
            flasher.update(i + 1, len(tasks), task.get("名称", ""))
            if process_replace_task(task, client, i, len(tasks)):
                success_count += 1
            else:
                fail_count += 1

            # 任务之间添加短暂延迟，避免API限流
            if i < len(tasks) - 1:
                print("  等待3秒后处理下一个任务...")
                time.sleep(3)

        # 输出统计结果
        print("\n" + "=" * 60)
        print("处理完成!")
        print(f"  成功: {success_count}")
        print(f"  失败: {fail_count}")
        print(f"  总计: {len(tasks)}")
        print("=" * 60)

        beep(failed=fail_count > 0)

    except FileNotFoundError as e:
        print(f"错误: {e}")
        beep(failed=True)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"错误: JSON文件解析失败 - {e}")
        beep(failed=True)
        sys.exit(1)
    except Exception as e:
        print(f"错误: {e}")
        beep(failed=True)
        sys.exit(1)
    finally:
        # 无论成功、失败还是用户中断，都恢复任务栏状态
        flasher.stop()


if __name__ == "__main__":
    main()
