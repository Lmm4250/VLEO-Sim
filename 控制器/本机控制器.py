"""仅在控制台选中「本机闭环」时加载。接口和单位见 说明/本机控制.md。
step 每 0.1 仿真秒执行一次。只给本次新到达的观测，真实轨姿和未来的帧不参与。
本例只检查指令通路。对地保持模式不加载这个文件。
"""
def step(packet, images):
    rate = [e['rate_rad_s'] for e in packet['events'] if e['sensor'] == 'gyro']
    t = packet['now_s']
    # 先检查陀螺确实有到达。两个小幅反向指令用于观察时延与飞轮响应。
    if rate and max(map(abs, rate[-1])) < 0.01 and 2.5 <= t < 3.5:
        torque = 2.0e-6 if t < 3.0 else -2.0e-6
        return {'mode':'add', 'torque_B_Nm':[torque, 0., 0.]}
    # 两个 100 ms 的端电压包检查转子正负号。必须先有实到的机务电流读数。
    if 4.0 <= t < 4.2 and any('motor_current_A' in e for e in packet['events'] if e['sensor']=='hk'):
        volts=0.0008 if t<4.1 else -0.0008
        return {'mode':'voltage','motor_voltage_V':[volts,0.,0.]}
    return {'mode':'hold'}

